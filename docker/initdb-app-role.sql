-- Run by the postgres image on its first start (an empty volume): the application role powererp_app
-- (docs/decisions/0038 §2, row-level security), with the password ERP_APP_DB_PASSWORD given to the db container.
-- No password: nothing here; migration 0050 then creates the role without login (and grants it), and the ERP keeps
-- connecting as the owner. An existing volume never runs this file: docker/README.md, "Row-level security".
-- The grants and the policies are not here: migration 0050 gives them, on the database the ERP migrates.
\getenv app_password ERP_APP_DB_PASSWORD
\if :{?app_password}
\else
\set app_password ''
\endif
SELECT :'app_password' <> '' AS has_app_password \gset
\if :has_app_password
CREATE ROLE powererp_app LOGIN PASSWORD :'app_password' NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
\endif
