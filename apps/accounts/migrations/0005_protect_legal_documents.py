from django.db import migrations


FORWARD_SQL = """
CREATE FUNCTION pigmentforge_protect_legal_document()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        IF OLD.status IN ('published', 'archived') THEN
            RAISE EXCEPTION
                'Published or archived legal documents cannot be deleted.'
                USING ERRCODE = '23514';
        END IF;

        RETURN OLD;
    END IF;

    IF OLD.status IN ('published', 'archived') THEN
        IF (
            NEW.id IS DISTINCT FROM OLD.id
            OR NEW.document_type IS DISTINCT FROM OLD.document_type
            OR NEW.version IS DISTINCT FROM OLD.version
            OR NEW.language IS DISTINCT FROM OLD.language
            OR NEW.title IS DISTINCT FROM OLD.title
            OR NEW.content IS DISTINCT FROM OLD.content
            OR NEW.requires_reacceptance
                IS DISTINCT FROM OLD.requires_reacceptance
            OR NEW.created_at IS DISTINCT FROM OLD.created_at
            OR NEW.published_at IS DISTINCT FROM OLD.published_at
        ) THEN
            RAISE EXCEPTION
                'Published or archived legal documents are immutable.'
                USING ERRCODE = '23514';
        END IF;

        IF OLD.status = 'published'
            AND NEW.status NOT IN ('published', 'archived')
        THEN
            RAISE EXCEPTION
                'Invalid published legal document transition.'
                USING ERRCODE = '23514';
        END IF;

        IF OLD.status = 'archived'
            AND NEW.status IS DISTINCT FROM OLD.status
        THEN
            RAISE EXCEPTION
                'Archived legal documents cannot change status.'
                USING ERRCODE = '23514';
        END IF;

        IF NEW.status = OLD.status
            AND NEW.updated_at IS DISTINCT FROM OLD.updated_at
        THEN
            RAISE EXCEPTION
                'Immutable legal document timestamps cannot be modified.'
                USING ERRCODE = '23514';
        END IF;
    END IF;

    IF OLD.status = 'draft'
        AND NEW.status NOT IN ('draft', 'published')
    THEN
        RAISE EXCEPTION
            'Draft legal documents must be published before archival.'
            USING ERRCODE = '23514';
    END IF;

    RETURN NEW;
END;
$$;

CREATE TRIGGER pigmentforge_legal_document_protection
BEFORE UPDATE OR DELETE
ON accounts_legaldocument
FOR EACH ROW
EXECUTE FUNCTION pigmentforge_protect_legal_document();
"""


REVERSE_SQL = """
DROP TRIGGER IF EXISTS pigmentforge_legal_document_protection
ON accounts_legaldocument;

DROP FUNCTION IF EXISTS pigmentforge_protect_legal_document();
"""


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0004_alter_legaldocument_options"),
    ]

    operations = [
        migrations.RunSQL(
            sql=FORWARD_SQL,
            reverse_sql=REVERSE_SQL,
        ),
    ]
