# BridgeLink on AWS — go-live runbook

Target: `https://erp.apicon.in` (web + API + QR links), Android app pointing at the same host. Region: **ap-south-1 (Mumbai)**.

```
Internet ──443──▶ EC2 (Elastic IP)  docker compose: web (Caddy: HTTPS + SPA + /static) → backend (gunicorn)
                                                    worker (Celery) · beat (Celery scheduler) · redis
                    │ IAM role                       │ private subnet, SG: 5432 from EC2 only
                    ▼                                ▼
                  S3 bucket (files, private)      RDS PostgreSQL 16 (automated backups + point-in-time restore)
```

## 1. Decide before starting
| Item | Default in this kit | Notes |
|---|---|---|
| Domain | `erp.apicon.in` | DNS A record → EC2 Elastic IP |
| EC2 | `t3.large` (2 vCPU, 8 GB), Ubuntu 24.04, 40 GB gp3 | OCR + PDF need the memory; `t3.xlarge` past ~150 daily users |
| RDS | PostgreSQL 16, `db.t4g.medium`, 50 GB gp3, backups 14 days | Multi-AZ for production uptime (about 2× the RDS cost) |
| Files | S3 `apicon-bridgelink-files`, private, versioning on | Access through the EC2 IAM role (no keys on the server) |
| Email | existing `noreply@apicon.in` (mail.apicon.in:465) | or Amazon SES |
| Approx. cost | about US$150–180 per month single-AZ | Check in the AWS Pricing Calculator before ordering |

## 2. Create the AWS resources (console, one time)
1. **VPC**: the default VPC is fine. Note two subnets in different AZs for RDS.
2. **Security groups**:
   - `bl-web`: inbound 80 and 443 from anywhere; 22 from the office IP only (or use SSM Session Manager with no port 22).
   - `bl-db`: inbound 5432 from `bl-web` only.
3. **S3**: create `apicon-bridgelink-files` in ap-south-1. Keep Block Public Access ON, turn versioning on, and use default encryption SSE-S3.
4. **IAM role** `bl-ec2` (EC2 trust) with an inline policy for that bucket only: `s3:GetObject`, `s3:PutObject`, `s3:DeleteObject`, `s3:ListBucket` on `arn:aws:s3:::apicon-bridgelink-files` and `/*`. Also attach `AmazonSSMManagedInstanceCore`.
5. **RDS**:
   - PostgreSQL 16, DB name `bridgelink`, user `bridgelink`, strong password.
   - Not publicly accessible; SG `bl-db`; storage encryption on.
   - Automated backups 14 days. This gives point-in-time restore, which covers the 15-minute RPO in the SRS.
   - Deletion protection on.
6. **EC2**:
   - Ubuntu 24.04, `t3.large`, 40 GB gp3 encrypted; SG `bl-web`; IAM role `bl-ec2`.
   - Allocate an **Elastic IP** and attach it.
7. **DNS**: `erp.apicon.in` A record → the Elastic IP. Wait until `dig erp.apicon.in` returns it. Caddy needs this before the first start so it can get the certificate.

## 3. Prepare the server
```bash
sudo apt-get update && sudo apt-get install -y docker.io docker-compose-v2 git
sudo usermod -aG docker ubuntu && newgrp docker
git clone https://github.com/anshul1504/apicon-real-infra-erp.git bridgelink && cd bridgelink
cp deploy/aws/.env.production.example deploy/aws/.env.production && chmod 600 deploy/aws/.env.production
nano deploy/aws/.env.production   # fill in: secret key, RDS host and password, SMTP password, Anthropic key (optional)
```
Keep the private repo access as a read-only **deploy key**. Make the GitHub repository private before go-live.

## 4. First deployment
```bash
deploy/aws/deploy.sh                       # build → check --deploy → migrate → collectstatic → start → health check
# one time only: company, roles, approval workflows, QR routes and the first super admin (asks for the password)
docker compose -f deploy/aws/docker-compose.prod.yml --env-file deploy/aws/.env.production run --rm backend \
  python manage.py bootstrap_live --admin-email it@apicon.in --entity-code APC --entity-name "Apicon Constructions Pvt Ltd"
```
Never run `seed_demo` on the live database.

Then sign in at `https://erp.apicon.in` and set up, in this order:
1. Settings → Companies (GSTIN, PAN, address)
2. Projects & Sites (with geofence)
3. Users and Role assignments
4. Approval workflows
5. Masters
6. Mobile App

## 5. Updates
```bash
cd ~/bridgelink && deploy/aws/deploy.sh
```
Migrations run before the new containers start. After a release that adds modules, run `bootstrap_live` again with the same arguments. It is idempotent and picks up new roles, grants and workflows.

## 6. Android release
1. Bump `versionCode` in `android/app/build.gradle.kts` for every release.
2. Build: `./gradlew assembleRelease -PapiBase=https://erp.apicon.in/api/v1/ -PwebBase=https://erp.apicon.in`
3. Sign with the company keystore. Keep the keystore and its passwords outside git, in a password manager plus an offline copy; losing it means users must reinstall.
4. Publish on Play Store (internal testing track first) or host the APK on S3/HTTPS.
5. Use Settings → Mobile App to set the "Latest version", and the "Minimum version" with the download link to force old apps to update.

## 7. Operations checklist
- **Health**: `https://erp.apicon.in/api/v1/health` returns 200 with `{"status":"ok"}`. Add a CloudWatch Synthetics canary or UptimeRobot on it.
- **Logs**: `docker compose -f deploy/aws/docker-compose.prod.yml --env-file deploy/aws/.env.production logs -f backend worker`. Logs rotate at 20 MB × 5.
- **Backups**:
  - RDS automated backups and PITR. Also take a manual snapshot before each major release.
  - S3 versioning.
  - Quarterly restore drill: restore a snapshot to a temporary instance and run `manage.py backup_fingerprint` against it.
- **Alarms** (CloudWatch → email): EC2 CPU above 80% for 15 minutes, EC2 status check failed, RDS free storage below 10 GB, RDS CPU above 80%.
- **Patching**: `sudo unattended-upgrades` on EC2 and the RDS maintenance window set to Sunday 02:00 IST.
- **Secrets**: only in `deploy/aws/.env.production` on the server, mode 600. Rotate the DB, SMTP and Anthropic keys if anyone leaves the team.

## 8. Go-live gate
- [ ] Repository private; no secrets in git history (`git log -p | grep -i password` reviewed)
- [ ] `check --deploy` clean (deploy.sh fails on errors)
- [ ] HTTPS certificate valid; http → https redirect works
- [ ] Sign-in OTP / password-reset email arrives from noreply@apicon.in
- [ ] File upload and download work (S3) on a material request attachment
- [ ] QR link `https://erp.apicon.in/q/APICON-MAIN` opens on a phone
- [ ] Android release build signs in against production
- [ ] RDS snapshot restore tested once
- [ ] Demo data absent (`bootstrap_live` used, not `seed_demo`)

## Current setup: small-server mode (bridgelink.apicon.in)
BridgeLink currently runs on the apicon.in EC2 next to the website (no RDS/S3), using `docker-compose.shared.yml` on top of
`docker-compose.prod.yml`. Releases are automatic: push to `main` → GitHub Actions tests → ECR → SSM runs
`deploy/aws/deploy-shared.sh` on the server. Daily backup: `deploy/aws/backup-shared.sh` (cron 03:30 IST). See docs/HANDOFF.md.
