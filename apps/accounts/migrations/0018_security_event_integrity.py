from django.db import migrations


FORWARD = """
ALTER TABLE accounts_securityevent
    ADD CONSTRAINT accounts_se_id_owner_unique UNIQUE (id, user_id);

ALTER TABLE accounts_notification
    ADD CONSTRAINT accounts_nt_event_owner_fk
    FOREIGN KEY (security_event_id, user_id)
    REFERENCES accounts_securityevent (id, user_id)
    DEFERRABLE INITIALLY DEFERRED;

CREATE FUNCTION accounts_protect_security_event() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF ROW(NEW.id, NEW.event_type, NEW.outcome, NEW.created_at,
           NEW.masked_ip, NEW.user_agent, NEW.metadata)
       IS DISTINCT FROM
       ROW(OLD.id, OLD.event_type, OLD.outcome, OLD.created_at,
           OLD.masked_ip, OLD.user_agent, OLD.metadata)
       OR (NEW.user_id IS DISTINCT FROM OLD.user_id
           AND NOT (OLD.user_id IS NOT NULL AND NEW.user_id IS NULL))
    THEN
        RAISE EXCEPTION 'Security event is immutable'
            USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER accounts_se_protect_update
BEFORE UPDATE ON accounts_securityevent
FOR EACH ROW EXECUTE FUNCTION accounts_protect_security_event();
"""

REVERSE = """
DROP TRIGGER accounts_se_protect_update ON accounts_securityevent;
DROP FUNCTION accounts_protect_security_event();
ALTER TABLE accounts_notification
    DROP CONSTRAINT accounts_nt_event_owner_fk;
ALTER TABLE accounts_securityevent
    DROP CONSTRAINT accounts_se_id_owner_unique;
"""


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0017_notification"),
    ]

    operations = [
        migrations.RunSQL(FORWARD, reverse_sql=REVERSE),
    ]
