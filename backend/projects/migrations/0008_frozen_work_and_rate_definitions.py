from django.db import migrations

SQL='''
CREATE FUNCTION bridgelink_frozen_project_definition() RETURNS trigger AS $$
BEGIN
 IF OLD.status IN ('approved','superseded','archived') THEN
  IF NEW.status NOT IN ('approved','superseded','archived') OR
     (to_jsonb(NEW) - ARRAY['status','version','updated_at','updated_by_id']) IS DISTINCT FROM
     (to_jsonb(OLD) - ARRAY['status','version','updated_at','updated_by_id']) THEN
   RAISE EXCEPTION 'Published project definitions are frozen; create a revision';
  END IF;
 END IF;
 RETURN NEW;
END; $$ LANGUAGE plpgsql;
CREATE TRIGGER frozen_work_definition BEFORE UPDATE ON projects_workitem
FOR EACH ROW EXECUTE FUNCTION bridgelink_frozen_project_definition();
CREATE TRIGGER frozen_sor_definition BEFORE UPDATE ON projects_scheduleofrates
FOR EACH ROW EXECUTE FUNCTION bridgelink_frozen_project_definition();
CREATE TRIGGER frozen_boq_definition BEFORE UPDATE ON projects_billofquantities
FOR EACH ROW EXECUTE FUNCTION bridgelink_frozen_project_definition();

CREATE FUNCTION bridgelink_frozen_rate_line() RETURNS trigger AS $$
DECLARE sid uuid; st text;
BEGIN
 IF TG_OP <> 'INSERT' THEN
  IF TG_TABLE_NAME='projects_sorline' THEN sid=OLD.sor_id; SELECT status INTO st FROM projects_scheduleofrates WHERE id=sid;
  ELSE sid=OLD.boq_id; SELECT status INTO st FROM projects_billofquantities WHERE id=sid; END IF;
  IF st NOT IN ('draft','returned','rejected') THEN RAISE EXCEPTION 'Published rate lines are frozen'; END IF;
 END IF;
 IF TG_OP <> 'DELETE' THEN
  IF TG_TABLE_NAME='projects_sorline' THEN sid=NEW.sor_id; SELECT status INTO st FROM projects_scheduleofrates WHERE id=sid;
  ELSE sid=NEW.boq_id; SELECT status INTO st FROM projects_billofquantities WHERE id=sid; END IF;
  IF st NOT IN ('draft','returned','rejected') THEN RAISE EXCEPTION 'Published rate lines are frozen'; END IF;
 END IF;
 IF TG_OP='DELETE' THEN RETURN OLD; END IF; RETURN NEW;
END; $$ LANGUAGE plpgsql;
CREATE TRIGGER frozen_sor_rate_line BEFORE INSERT OR UPDATE OR DELETE ON projects_sorline
FOR EACH ROW EXECUTE FUNCTION bridgelink_frozen_rate_line();
CREATE TRIGGER frozen_boq_rate_line BEFORE INSERT OR UPDATE OR DELETE ON projects_boqline
FOR EACH ROW EXECUTE FUNCTION bridgelink_frozen_rate_line();
CREATE TRIGGER immutable_wbs_work_binding BEFORE UPDATE OR DELETE ON projects_wbsworkbinding
FOR EACH ROW EXECUTE FUNCTION bridgelink_immutable_security_history();
'''
REVERSE='''
DROP TRIGGER immutable_wbs_work_binding ON projects_wbsworkbinding;
DROP TRIGGER frozen_boq_rate_line ON projects_boqline;
DROP TRIGGER frozen_sor_rate_line ON projects_sorline;
DROP TRIGGER frozen_boq_definition ON projects_billofquantities;
DROP TRIGGER frozen_sor_definition ON projects_scheduleofrates;
DROP TRIGGER frozen_work_definition ON projects_workitem;
DROP FUNCTION bridgelink_frozen_rate_line();
DROP FUNCTION bridgelink_frozen_project_definition();
'''


class Migration(migrations.Migration):
    dependencies=[('projects','0007_workitem_uom_snapshot')]
    operations=[migrations.RunSQL(SQL,REVERSE)]
