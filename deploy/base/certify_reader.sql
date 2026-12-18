-- The Portal's read-only database role, certify_reader: it reads the ledger columns the Portal shows and nothing else
-- in inji_certify. scripts/deploy.sh runs this file on every deploy, against a fresh or an existing database: it
-- creates the role when missing, then sets its password and its grants, so a changed password or grant reaches it.
--   CERTIFY_DB_PASSWORD=<password> psql -v ON_ERROR_STOP=1 -f deploy/base/certify_reader.sql
-- The password comes from the environment into a psql variable: it never sits on a command line, and :'...' quotes it.
-- PUBLIC keeps Postgres's default CONNECT on the other databases and its reads of the system catalogs.
\set ON_ERROR_STOP on
\connect inji_certify

\getenv reader_password CERTIFY_DB_PASSWORD
\if :{?reader_password}
SELECT :'reader_password' = '' AS reader_password_missing \gset
\else
\set reader_password_missing true
\endif
\if :reader_password_missing
DO $$ BEGIN RAISE EXCEPTION 'CERTIFY_DB_PASSWORD is not set: set it in .env'; END $$;
\endif

BEGIN;
SELECT 'CREATE ROLE certify_reader' WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'certify_reader') \gexec
ALTER ROLE certify_reader WITH LOGIN PASSWORD :'reader_password';

GRANT CONNECT ON DATABASE inji_certify TO certify_reader;
GRANT USAGE ON SCHEMA certify TO certify_reader;
-- Only these columns: a right given on the table by hand is taken back first.
REVOKE ALL ON certify.ledger FROM certify_reader;
GRANT SELECT (id, credential_id, issuance_date, credential_type, indexed_attributes, credential_status_details)
  ON certify.ledger TO certify_reader;
-- No temporary tables for any role without its own grant (Certify connects as the superuser).
REVOKE TEMP ON DATABASE inji_certify FROM PUBLIC;
COMMIT;
