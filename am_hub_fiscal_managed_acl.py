"""Exact managed PG17 catalog exceptions, not authorization or provisioning.
All inputs are static SQL fragments using catalog aliases r, c and n. A role
or relation outside the verified shape is never an exception.
"""
MANAGED_BOOTSTRAP_EDGE_REJECT = """(m.member=r.oid OR m.roleid=r.oid)
      AND (m.roleid=r.oid AND m.member<>r.oid AND m.grantor=10
        AND m.admin_option AND NOT m.inherit_option AND NOT m.set_option
        AND EXISTS(SELECT FROM pg_roles g JOIN pg_roles a ON a.oid=m.member
          WHERE g.oid=m.grantor AND g.rolname='supabase_admin' AND g.rolsuper
          AND a.rolname='postgres' AND a.rolcanlogin AND a.rolcreaterole
          AND a.rolbypassrls AND NOT a.rolsuper AND NOT pg_has_role(a.oid,g.oid,'MEMBER')
          AND NOT pg_has_role(r.oid,a.oid,'SET') AND NOT pg_has_role(r.oid,a.oid,'USAGE')
          AND NOT pg_has_role(a.oid,r.oid,'SET') AND NOT pg_has_role(a.oid,r.oid,'USAGE'))) IS NOT TRUE)"""

MANAGED_INACCESSIBLE_EXTENSION_SELECT = """(n.nspname='extensions' AND c.relname IN ('pg_stat_statements','pg_stat_statements_info') AND c.relkind='v'
       AND NOT has_schema_privilege(n.oid,'USAGE') AND n.nspowner=c.relowner
       AND EXISTS(SELECT FROM pg_roles a JOIN pg_roles g ON g.oid=10
         WHERE a.oid=c.relowner AND a.rolname='postgres' AND a.rolcanlogin AND a.rolcreaterole
         AND a.rolbypassrls AND NOT a.rolsuper AND g.rolname='supabase_admin' AND g.rolsuper
         AND NOT pg_has_role(a.oid,g.oid,'MEMBER'))
       AND EXISTS (SELECT FROM pg_depend d JOIN pg_extension e ON d.refclassid='pg_extension'::regclass AND e.oid=d.refobjid
         WHERE d.classid='pg_class'::regclass AND d.objid=c.oid AND d.objsubid=0 AND d.refobjsubid=0 AND d.deptype='e'
         AND e.extname='pg_stat_statements' AND e.extnamespace=n.oid AND e.extowner=c.relowner AND e.extversion='1.11' AND e.extrelocatable)
       AND NOT EXISTS(SELECT FROM aclexplode(n.nspacl) a WHERE a.grantee=0)
       AND EXISTS(SELECT FROM pg_roles d WHERE d.rolname='dashboard_user')
       AND cardinality(c.relacl)=3
       AND NOT EXISTS((SELECT grantor,grantee,privilege_type,is_grantable FROM aclexplode(c.relacl)) EXCEPT ALL (SELECT c.relowner,c.relowner,d.privilege_type,true FROM aclexplode(acldefault('r',c.relowner)) d
        UNION ALL SELECT c.relowner,0::oid,'SELECT'::text,false
        UNION ALL SELECT c.relowner,dash.oid,d.privilege_type,false
          FROM pg_roles dash CROSS JOIN LATERAL aclexplode(acldefault('r',c.relowner)) d
          WHERE dash.rolname='dashboard_user'))
       AND NOT EXISTS((SELECT c.relowner,c.relowner,d.privilege_type,true FROM aclexplode(acldefault('r',c.relowner)) d
        UNION ALL SELECT c.relowner,0::oid,'SELECT'::text,false
        UNION ALL SELECT c.relowner,dash.oid,d.privilege_type,false
          FROM pg_roles dash CROSS JOIN LATERAL aclexplode(acldefault('r',c.relowner)) d
          WHERE dash.rolname='dashboard_user') EXCEPT ALL (SELECT grantor,grantee,privilege_type,is_grantable FROM aclexplode(c.relacl)))
       AND NOT EXISTS(SELECT FROM pg_attribute a WHERE a.attrelid=c.oid AND a.attacl IS NOT NULL))"""
