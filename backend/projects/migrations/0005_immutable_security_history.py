from django.db import migrations

SQL='''
CREATE FUNCTION bridgelink_immutable_security_history() RETURNS trigger AS $$
BEGIN RAISE EXCEPTION 'Security history is append-only'; END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER immutable_security_event BEFORE UPDATE OR DELETE ON projects_securityevent
FOR EACH ROW EXECUTE FUNCTION bridgelink_immutable_security_history();
CREATE TRIGGER immutable_security_alert BEFORE UPDATE OR DELETE ON projects_securityalert
FOR EACH ROW EXECUTE FUNCTION bridgelink_immutable_security_history();
'''
REVERSE='''
DROP TRIGGER immutable_security_alert ON projects_securityalert;
DROP TRIGGER immutable_security_event ON projects_securityevent;
DROP FUNCTION bridgelink_immutable_security_history();
'''


class Migration(migrations.Migration):
    dependencies=[('projects','0004_contractsecurity_securityaction_securityalert_and_more')]
    operations=[migrations.RunSQL(SQL,REVERSE)]
