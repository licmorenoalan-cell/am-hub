-- REVIEW-ONLY. Never run from app startup/deployment. Pre-create the exact
-- five NOLOGIN roles and an empty owner-authorized private schema in one
-- separately approved deployment transaction. See docs/own-fee-ledger-review.md.
BEGIN;
DO $preflight$
DECLARE r record; n int;
BEGIN
  IF current_user <> 'amhub_fee_owner' OR
     NOT EXISTS (SELECT 1 FROM pg_namespace WHERE nspname='fee_private' AND nspowner=current_user::regrole) OR
     EXISTS (SELECT 1 FROM pg_class c JOIN pg_namespace s ON s.oid=c.relnamespace WHERE s.nspname='fee_private') OR
     EXISTS (SELECT 1 FROM pg_proc p JOIN pg_namespace s ON s.oid=p.pronamespace WHERE s.nspname='fee_private')
  THEN RAISE EXCEPTION 'Fee installer requires an empty exact owner schema'; END IF;
  SELECT count(*) INTO n FROM pg_roles WHERE rolname IN ('amhub_fee_owner','amhub_fee_authorizer','amhub_fee_agreement_runtime','amhub_fee_batch_runtime','amhub_fee_status_reader')
    AND NOT (rolcanlogin OR rolinherit OR rolsuper OR rolbypassrls OR rolcreatedb OR rolcreaterole OR rolreplication);
  IF n<>5 THEN RAISE EXCEPTION 'Fee roles not verified'; END IF;
  -- No role may inherit or assume another role. Managed bootstrap ADMIN-only
  -- ingress is allowed only for exact trusted Supabase metadata; no API access.
  IF EXISTS (
    SELECT 1 FROM pg_auth_members m JOIN pg_roles target ON target.oid=m.roleid
      JOIN pg_roles member ON member.oid=m.member JOIN pg_roles grantor ON grantor.oid=m.grantor
    WHERE (member.rolname IN ('amhub_fee_owner','amhub_fee_authorizer','amhub_fee_agreement_runtime','amhub_fee_batch_runtime','amhub_fee_status_reader'))
       OR (target.rolname IN ('amhub_fee_owner','amhub_fee_authorizer','amhub_fee_agreement_runtime','amhub_fee_batch_runtime','amhub_fee_status_reader') AND NOT (
          (member.rolname='postgres' AND grantor.oid=10 AND grantor.rolname='supabase_admin' AND grantor.rolsuper
             AND member.rolcreaterole AND NOT member.rolsuper AND member.rolbypassrls
             AND member.rolcanlogin AND member.rolinherit AND member.rolcreatedb AND member.rolreplication
             AND m.admin_option AND NOT m.set_option AND NOT m.inherit_option
             AND NOT pg_has_role(member.oid,target.oid,'USAGE')
             AND (NOT pg_has_role(member.oid,target.oid,'SET') OR
                  (target.rolname='amhub_fee_owner' AND session_user='postgres' AND EXISTS (
                     SELECT 1 FROM pg_auth_members tmp WHERE tmp.roleid=target.oid AND tmp.member=member.oid AND tmp.grantor=member.oid
                       AND NOT tmp.admin_option AND tmp.set_option AND NOT tmp.inherit_option))))
          OR
          (target.rolname='amhub_fee_owner' AND session_user='postgres' AND member.rolname='postgres'
             AND grantor.rolname='postgres' AND NOT m.admin_option AND m.set_option AND NOT m.inherit_option)
       ))) THEN RAISE EXCEPTION 'Fee role membership not verified'; END IF;
  -- The temporary owner SET edge, if needed, must be removed and separately
  -- verified after installation. No public or API role gets schema access.
  IF EXISTS (SELECT 1 FROM pg_namespace s CROSS JOIN LATERAL aclexplode(coalesce(s.nspacl,acldefault('n',s.nspowner))) a
      WHERE s.nspname='fee_private' AND a.grantee<>s.nspowner)
  THEN RAISE EXCEPTION 'Fee schema already has non-owner grants'; END IF;
  FOR r IN SELECT oid FROM pg_roles WHERE rolname IN ('anon','authenticated','service_role','dashboard_user') LOOP
    IF EXISTS (SELECT 1 FROM pg_roles x WHERE x.rolname IN ('amhub_fee_owner','amhub_fee_authorizer','amhub_fee_agreement_runtime','amhub_fee_batch_runtime','amhub_fee_status_reader')
      AND pg_has_role(r.oid,x.oid,'MEMBER')) THEN RAISE EXCEPTION 'Fee API membership not allowed'; END IF;
  END LOOP;
END
$preflight$;

CREATE TABLE fee_private.intents (
 token text PRIMARY KEY CHECK(token ~ '^[a-f0-9]{64}$'),
 actor text NOT NULL CHECK(actor ~ '^[a-f0-9]{64}$'),
 purpose text NOT NULL CHECK(purpose IN ('agreement','reserve','revalidate','approve','hold','read_agreement','read_period')),
 payload jsonb NOT NULL,
 payload_hash text NOT NULL CHECK(payload_hash ~ '^[a-f0-9]{64}$'),
 created_at timestamptz NOT NULL, expires_at timestamptz NOT NULL, consumed_at timestamptz,
 CHECK(expires_at>created_at AND expires_at<=created_at+interval '3 minutes')
);
CREATE TABLE fee_private.identities (
 profile_id text PRIMARY KEY,
 cuit text NOT NULL UNIQUE,
 UNIQUE(profile_id,cuit)
);
CREATE TABLE fee_private.agreements (
 scope_key text PRIMARY KEY CHECK(scope_key ~ '^[a-f0-9]{64}$'),
 issuer_profile text NOT NULL, receiver_profile text NOT NULL,
 issuer_cuit text NOT NULL, receiver_cuit text NOT NULL,
 client_label_hash text NOT NULL CHECK(client_label_hash ~ '^[a-f0-9]{64}$'),
 current_revision integer NOT NULL CHECK(current_revision>=1),
 UNIQUE(issuer_cuit,receiver_cuit),
 UNIQUE(issuer_profile,receiver_profile),
 FOREIGN KEY(issuer_profile,issuer_cuit) REFERENCES fee_private.identities(profile_id,cuit),
 FOREIGN KEY(receiver_profile,receiver_cuit) REFERENCES fee_private.identities(profile_id,cuit)
);
CREATE TABLE fee_private.agreement_revisions (
 scope_key text NOT NULL REFERENCES fee_private.agreements(scope_key),
 revision integer NOT NULL CHECK(revision>=1),
 billing_from date NOT NULL, billing_to date, base_month date NOT NULL,
 base_amount numeric(14,2) NOT NULL CHECK(base_amount>0),
 currency text NOT NULL CHECK(currency IN ('ARS','USD')),
 adjustment text NOT NULL CHECK(adjustment IN ('FIJO','IPC_TRIMESTRAL_COMPUESTO')),
 first_adjustment date, lag_months integer NOT NULL,
 rounding text NOT NULL CHECK(rounding IN ('CENTAVO','PESO')),
 active boolean NOT NULL, full_first_month boolean NOT NULL,
 evidence_hash text NOT NULL CHECK(evidence_hash ~ '^[a-f0-9]{64}$'),
 actor text NOT NULL CHECK(actor ~ '^[a-f0-9]{64}$'), reviewed_at timestamptz NOT NULL,
 PRIMARY KEY(scope_key,revision), CHECK(billing_to IS NULL OR billing_to>=billing_from),
 CHECK((adjustment='FIJO' AND first_adjustment IS NULL AND lag_months=0)
    OR (adjustment='IPC_TRIMESTRAL_COMPUESTO' AND currency='ARS' AND lag_months IN (1,2)
        AND first_adjustment IS NOT NULL AND first_adjustment=(base_month+interval '3 months')::date)),
 CHECK(currency<>'USD' OR rounding='CENTAVO'),
 CHECK(rounding<>'PESO' OR base_amount=trunc(base_amount))
);
CREATE TABLE fee_private.periods (
 period_key text PRIMARY KEY CHECK(period_key ~ '^[a-f0-9]{64}$'),
 scope_key text NOT NULL REFERENCES fee_private.agreements(scope_key),
 issuer_cuit text NOT NULL,receiver_cuit text NOT NULL,
 service_period date NOT NULL CHECK(extract(day FROM service_period)=1),
 agreement_revision int NOT NULL, preview_revision text NOT NULL CHECK(preview_revision ~ '^[a-f0-9]{64}$'),
 version int NOT NULL CHECK(version>=1),
 amount numeric(14,2) NOT NULL CHECK(amount>0),currency text NOT NULL CHECK(currency IN ('ARS','USD')),
 ipc_hash text NOT NULL CHECK(ipc_hash='' OR ipc_hash ~ '^[a-f0-9]{64}$'),
 check_state text NOT NULL CHECK(check_state IN ('declared_no_invoice','declared_original','declared_nc','uncertain')),
 check_date date NOT NULL,check_hash text NOT NULL CHECK(check_hash ~ '^[a-f0-9]{64}$'),
 plan_state text NOT NULL CHECK(plan_state IN ('planned','review_approved','hold')),
 -- Separate truth domains. No function in this increment can set a
 -- positive issue/send/payment status.
 issue_state text NOT NULL DEFAULT 'unverified' CHECK(issue_state IN ('unverified','issued','uncertain')),
 send_state text NOT NULL DEFAULT 'unverified' CHECK(send_state IN ('unverified','sent','uncertain')),
 payment_state text NOT NULL DEFAULT 'unverified' CHECK(payment_state IN ('unverified','paid','uncertain')),
 planned_at timestamptz NOT NULL,planned_by text NOT NULL,
 approved_at timestamptz,approved_by text,
 UNIQUE(issuer_cuit,receiver_cuit,service_period),
 UNIQUE(scope_key,service_period),
 FOREIGN KEY(scope_key,agreement_revision) REFERENCES fee_private.agreement_revisions(scope_key,revision)
);
CREATE TABLE fee_private.events (
 period_key text REFERENCES fee_private.periods(period_key), version int NOT NULL,
 kind text NOT NULL CHECK(kind IN ('planned','revalidated','review_approved','hold')),
 actor text NOT NULL CHECK(actor ~ '^[a-f0-9]{64}$'),
 observed_at timestamptz NOT NULL, proof_hash text NOT NULL CHECK(proof_hash ~ '^[a-f0-9]{64}$'),
 PRIMARY KEY(period_key,version)
);
DO $rls$ DECLARE t text; BEGIN
 FOR t IN SELECT unnest(ARRAY['intents','identities','agreements','agreement_revisions','periods','events']) LOOP
   EXECUTE format('ALTER TABLE fee_private.%I ENABLE ROW LEVEL SECURITY',t);
   EXECUTE format('ALTER TABLE fee_private.%I FORCE ROW LEVEL SECURITY',t);
   EXECUTE format('CREATE POLICY owner_only ON fee_private.%I TO amhub_fee_owner USING (current_user = ''amhub_fee_owner'') WITH CHECK (current_user = ''amhub_fee_owner'')',t);
 END LOOP;
END $rls$;

CREATE FUNCTION fee_private.keys_are(p jsonb, expected text[]) RETURNS boolean LANGUAGE sql IMMUTABLE
SET search_path=pg_catalog AS $$
 SELECT jsonb_typeof(p)='object' AND
   (SELECT array_agg(k ORDER BY k) FROM jsonb_object_keys(p) k) IS NOT DISTINCT FROM
   (SELECT array_agg(k ORDER BY k) FROM unnest(expected) k)
$$;
CREATE FUNCTION fee_private.month_date(v text) RETURNS date LANGUAGE plpgsql IMMUTABLE
SET search_path=pg_catalog AS $$
BEGIN
 IF v IS NULL OR v !~ '^20[0-9]{2}-(0[1-9]|1[0-2])$' THEN RAISE EXCEPTION 'Invalid period'; END IF;
 RETURN (v||'-01')::date;
END $$;
CREATE FUNCTION fee_private.cuit_ok(v text) RETURNS boolean LANGUAGE plpgsql IMMUTABLE
SET search_path=pg_catalog AS $$
DECLARE i int; s int:=0; digit int; w int[]:=ARRAY[5,4,3,2,7,6,5,4,3,2];
BEGIN
 IF v IS NULL OR v !~ '^(20|23|24|27|30|33|34)[0-9]{9}$' THEN RETURN false; END IF;
 FOR i IN 1..10 LOOP s:=s+substring(v,i,1)::int*w[i];END LOOP;
 digit:=11-(s%11);
 IF digit=11 THEN digit:=0;ELSIF digit=10 THEN digit:=9;END IF;
 RETURN digit=substring(v,11,1)::int;
END $$;
CREATE FUNCTION fee_private.hex64(v text) RETURNS boolean LANGUAGE sql IMMUTABLE SET search_path=pg_catalog AS $$
 SELECT coalesce(v ~ '^[a-f0-9]{64}$',false)
$$;
CREATE FUNCTION fee_private.scope_key(ip text,rp text,ic text,rc text) RETURNS text LANGUAGE sql IMMUTABLE
SET search_path=pg_catalog AS $$
 SELECT encode(sha256(convert_to('AMHUB_OWN_FEE_SCOPE_V1|'||ip||'|'||rp||'|'||ic||'|'||rc,'UTF8')),'hex')
$$;
CREATE FUNCTION fee_private.period_key(s text,d date) RETURNS text LANGUAGE sql IMMUTABLE
SET search_path=pg_catalog AS $$
 SELECT encode(sha256(convert_to('AMHUB_OWN_FEE_PERIOD_V1|'||s||'|'||to_char(d,'YYYY-MM'),'UTF8')),'hex')
$$;
CREATE FUNCTION fee_private.amount_value(v text) RETURNS numeric LANGUAGE plpgsql IMMUTABLE
SET search_path=pg_catalog AS $$
BEGIN
 IF v IS NULL OR v !~ '^[0-9]{1,10}(\.[0-9]{1,2})?$' OR v::numeric<=0 THEN RAISE EXCEPTION 'Invalid amount'; END IF;
 RETURN v::numeric;
END $$;

CREATE FUNCTION fee_private.issue_intent(t text,a text,k text,p jsonb) RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,fee_private AS $$
DECLARE fields text[];
BEGIN
 fields:=CASE k
 WHEN 'agreement' THEN ARRAY['scope_key','expected_revision','issuer_profile','receiver_profile','issuer_cuit','receiver_cuit','client_label_hash','billing_from','billing_to','base_month','base_amount','currency','adjustment','first_adjustment','lag_months','rounding','active','full_first_month','evidence_hash']
 WHEN 'reserve' THEN ARRAY['scope_key','agreement_revision','period','preview_revision','amount','currency','check_state','check_date','check_hash','account_clear','ipc_hash']
 WHEN 'revalidate' THEN ARRAY['scope_key','agreement_revision','period','preview_revision','amount','currency','check_state','check_date','check_hash','account_clear','ipc_hash','expected_version']
 WHEN 'approve' THEN ARRAY['scope_key','period','agreement_revision','preview_revision','expected_version','check_date','check_hash','account_clear']
 WHEN 'hold' THEN ARRAY['scope_key','period','expected_version','check_state','check_hash','check_date']
 WHEN 'read_agreement' THEN ARRAY['scope_key']
 WHEN 'read_period' THEN ARRAY['scope_key','period'] END;
 IF NOT fee_private.hex64(t) OR NOT fee_private.hex64(a) OR fields IS NULL OR
    p IS NULL OR octet_length(p::text)>4096 OR NOT coalesce(fee_private.keys_are(p,fields),false)
    OR NOT fee_private.hex64(p->>'scope_key')
 THEN RAISE EXCEPTION 'Invalid reviewed intent'; END IF;
 -- Check the exact lexical contract before any private payload is retained.
 IF k='agreement' AND (
    NOT coalesce(p->>'issuer_profile' ~ '^[A-Za-z0-9_-]{1,128}$',false)
    OR NOT coalesce(p->>'receiver_profile' ~ '^[A-Za-z0-9_-]{1,128}$',false)
    OR NOT fee_private.cuit_ok(p->>'issuer_cuit') OR NOT fee_private.cuit_ok(p->>'receiver_cuit')
    OR NOT fee_private.hex64(p->>'client_label_hash') OR NOT fee_private.hex64(p->>'evidence_hash')
    OR NOT coalesce(p->>'expected_revision' ~ '^[0-9]{1,8}$',false)
    OR NOT coalesce(p->>'billing_from' ~ '^20[0-9]{2}-(0[1-9]|1[0-2])$',false)
    OR NOT coalesce(p->>'billing_to' ~ '^(|20[0-9]{2}-(0[1-9]|1[0-2]))$',false)
    OR NOT coalesce(p->>'base_month' ~ '^20[0-9]{2}-(0[1-9]|1[0-2])$',false)
    OR NOT coalesce(p->>'first_adjustment' ~ '^(|20[0-9]{2}-(0[1-9]|1[0-2]))$',false)
    OR NOT coalesce(p->>'base_amount' ~ '^[0-9]{1,10}(\.[0-9]{1,2})?$',false)
    OR NOT coalesce(p->>'currency' IN ('ARS','USD'),false)
    OR NOT coalesce(p->>'adjustment' IN ('FIJO','IPC_TRIMESTRAL_COMPUESTO'),false)
    OR NOT coalesce(p->>'rounding' IN ('CENTAVO','PESO'),false)
    OR NOT coalesce(p->>'lag_months' ~ '^[0-2]$',false)
    OR jsonb_typeof(p->'active') IS DISTINCT FROM 'boolean' OR jsonb_typeof(p->'full_first_month') IS DISTINCT FROM 'boolean'
 ) THEN RAISE EXCEPTION 'Invalid agreement intent shape'; END IF;
 IF k IN ('reserve','revalidate','approve','hold','read_period') AND NOT coalesce(p->>'period' ~ '^20[0-9]{2}-(0[1-9]|1[0-2])$',false)
 THEN RAISE EXCEPTION 'Invalid period intent shape';END IF;
 IF k IN ('reserve','revalidate','approve') AND (NOT coalesce(p->>'agreement_revision' ~ '^[1-9][0-9]{0,7}$',false)
      OR NOT fee_private.hex64(p->>'preview_revision')) THEN RAISE EXCEPTION 'Invalid revision intent shape';END IF;
 IF k IN ('revalidate','approve','hold') AND NOT coalesce(p->>'expected_version' ~ '^[1-9][0-9]{0,7}$',false)
 THEN RAISE EXCEPTION 'Invalid version intent shape';END IF;
 IF k IN ('reserve','revalidate','hold') AND (NOT fee_private.hex64(p->>'check_hash') OR
      NOT coalesce(p->>'check_date' ~ '^20[0-9]{2}-[0-9]{2}-[0-9]{2}$',false)
      OR NOT coalesce(p->>'check_state' IN ('declared_no_invoice','declared_original','declared_nc','uncertain'),false))
 THEN RAISE EXCEPTION 'Invalid check intent shape';END IF;
 IF k IN ('reserve','revalidate') AND (NOT coalesce(p->>'amount' ~ '^[0-9]{1,10}(\.[0-9]{1,2})?$',false)
      OR NOT coalesce(p->>'currency' IN ('ARS','USD'),false)
      OR jsonb_typeof(p->'account_clear') IS DISTINCT FROM 'boolean'
      OR NOT coalesce(p->>'ipc_hash'='' OR fee_private.hex64(p->>'ipc_hash'),false))
 THEN RAISE EXCEPTION 'Invalid reserve intent shape';END IF;
 IF k='approve' AND (NOT fee_private.hex64(p->>'check_hash')
      OR NOT coalesce(p->>'check_date' ~ '^20[0-9]{2}-[0-9]{2}-[0-9]{2}$',false)
      OR jsonb_typeof(p->'account_clear') IS DISTINCT FROM 'boolean')
 THEN RAISE EXCEPTION 'Invalid fresh approval check';END IF;
 INSERT INTO fee_private.intents(token,actor,purpose,payload,payload_hash,created_at,expires_at)
 VALUES(t,a,k,p,encode(sha256(convert_to(p::text,'UTF8')),'hex'),statement_timestamp(),statement_timestamp()+interval '3 minutes');
 RETURN true;
END $$;
CREATE FUNCTION fee_private.consume(t text,k text) RETURNS TABLE(actor text,payload jsonb)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,fee_private AS $$
DECLARE a text;p jsonb;e timestamptz;used timestamptz;
BEGIN
 IF NOT fee_private.hex64(t) THEN RAISE EXCEPTION 'Intent not admitted'; END IF;
 SELECT i.actor,i.payload,i.expires_at,i.consumed_at INTO a,p,e,used FROM fee_private.intents i
 WHERE i.token=t AND i.purpose=k FOR UPDATE;
 -- Check the clock after the row lock, not only in a pre-lock predicate.
 IF NOT FOUND OR used IS NOT NULL OR e<=clock_timestamp() THEN RAISE EXCEPTION 'Intent not admitted'; END IF;
 UPDATE fee_private.intents i SET consumed_at=clock_timestamp(),payload='{}'::jsonb WHERE i.token=t;
 RETURN QUERY SELECT a,p;
END $$;
CREATE FUNCTION fee_private.assert_live(t text) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,fee_private AS $$
BEGIN
 IF NOT EXISTS(SELECT 1 FROM fee_private.intents WHERE token=t AND consumed_at IS NOT NULL AND expires_at>clock_timestamp())
 THEN RAISE EXCEPTION 'Intent expired during review';END IF;
END $$;
CREATE FUNCTION fee_private.redact_expired() RETURNS integer
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,fee_private AS $$
DECLARE n int;
BEGIN
 UPDATE fee_private.intents i SET payload='{}'::jsonb WHERE i.token IN (
   SELECT q.token FROM fee_private.intents q WHERE q.expires_at<=clock_timestamp() AND q.payload<>'{}'::jsonb
   ORDER BY q.expires_at,q.token LIMIT 100 FOR UPDATE SKIP LOCKED);
 GET DIAGNOSTICS n=ROW_COUNT;
 RETURN n;
END $$;

CREATE FUNCTION fee_private.revise_agreement(t text) RETURNS integer
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,fee_private AS $$
DECLARE a text; p jsonb; s text; ip text; rp text; ic text; rc text; v int; old fee_private.agreements%ROWTYPE;
 b date; e date; bm date; f date; amount numeric; lag int;
BEGIN
 SELECT actor,payload INTO STRICT a,p FROM fee_private.consume(t,'agreement');
 s:=p->>'scope_key';ip:=p->>'issuer_profile';rp:=p->>'receiver_profile';ic:=p->>'issuer_cuit';rc:=p->>'receiver_cuit';
 IF ip IS NULL OR rp IS NULL OR ip !~ '^[A-Za-z0-9_-]{1,128}$' OR rp !~ '^[A-Za-z0-9_-]{1,128}$' OR ip=rp
    OR NOT fee_private.cuit_ok(ic) OR NOT fee_private.cuit_ok(rc) OR ic=rc OR
    s<>fee_private.scope_key(ip,rp,ic,rc) OR NOT fee_private.hex64(p->>'client_label_hash') OR NOT fee_private.hex64(p->>'evidence_hash')
    OR NOT coalesce(p->>'expected_revision' ~ '^[0-9]{1,8}$',false)
    OR jsonb_typeof(p->'active') IS DISTINCT FROM 'boolean' OR jsonb_typeof(p->'full_first_month') IS DISTINCT FROM 'boolean'
    OR NOT coalesce(p->>'lag_months' ~ '^[0-2]$',false)
 THEN RAISE EXCEPTION 'Agreement identity or review not admitted'; END IF;
 v:=(p->>'expected_revision')::int;b:=fee_private.month_date(p->>'billing_from');bm:=fee_private.month_date(p->>'base_month');
 e:=CASE WHEN p->>'billing_to'='' THEN NULL ELSE fee_private.month_date(p->>'billing_to') END;
 f:=CASE WHEN p->>'first_adjustment'='' THEN NULL ELSE fee_private.month_date(p->>'first_adjustment') END;
 amount:=fee_private.amount_value(p->>'base_amount');lag:=(p->>'lag_months')::int;
 PERFORM pg_advisory_xact_lock(hashtextextended(s,0));
 SELECT * INTO old FROM fee_private.agreements WHERE scope_key=s FOR UPDATE;
 PERFORM fee_private.assert_live(t);
 IF old.scope_key IS NULL THEN
   IF v<>0 THEN RAISE EXCEPTION 'Agreement revision changed'; END IF;
   -- One stable taxpayer/profile binding across every issuer/receiver pair.
   -- Sorted insert order avoids reverse-pair deadlocks; unique CUIT prevents
   -- aliases from creating independent agreement or period identities.
   INSERT INTO fee_private.identities(profile_id,cuit)
     SELECT x.profile_id,x.cuit FROM (VALUES(ip,ic),(rp,rc)) x(profile_id,cuit) ORDER BY x.profile_id
     ON CONFLICT(profile_id) DO NOTHING;
   IF NOT EXISTS(SELECT 1 FROM fee_private.identities WHERE profile_id=ip AND cuit=ic)
      OR NOT EXISTS(SELECT 1 FROM fee_private.identities WHERE profile_id=rp AND cuit=rc)
   THEN RAISE EXCEPTION 'Stable party identity changed';END IF;
   PERFORM fee_private.assert_live(t);
   INSERT INTO fee_private.agreements VALUES(s,ip,rp,ic,rc,p->>'client_label_hash',1);
 ELSE
   IF old.current_revision<>v OR old.issuer_profile<>ip OR old.receiver_profile<>rp OR old.issuer_cuit<>ic OR old.receiver_cuit<>rc OR old.client_label_hash<>p->>'client_label_hash'
   THEN RAISE EXCEPTION 'Agreement revision changed'; END IF;
   UPDATE fee_private.agreements SET current_revision=v+1 WHERE scope_key=s;
 END IF;
 PERFORM fee_private.assert_live(t);
 INSERT INTO fee_private.agreement_revisions VALUES(s,v+1,b,e,bm,amount,p->>'currency',p->>'adjustment',f,lag,p->>'rounding',
   (p->>'active')::boolean,(p->>'full_first_month')::boolean,p->>'evidence_hash',a,clock_timestamp());
 PERFORM fee_private.assert_live(t);
 RETURN v+1;
END $$;

CREATE FUNCTION fee_private.reserve_period(t text) RETURNS text
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,fee_private AS $$
DECLARE a text;p jsonb;s text;d date;k text;today date;v int;amount numeric;
 agr fee_private.agreements%ROWTYPE; rev fee_private.agreement_revisions%ROWTYPE; old fee_private.periods%ROWTYPE;
BEGIN
 SELECT actor,payload INTO STRICT a,p FROM fee_private.consume(t,'reserve');
 s:=p->>'scope_key';d:=fee_private.month_date(p->>'period');k:=fee_private.period_key(s,d);
 today:=(clock_timestamp() AT TIME ZONE 'America/Argentina/Buenos_Aires')::date;
 IF d>=date_trunc('month',today)::date OR NOT coalesce(p->>'agreement_revision' ~ '^[1-9][0-9]{0,7}$',false)
    OR NOT fee_private.hex64(p->>'preview_revision') OR NOT fee_private.hex64(p->>'check_hash')
    OR p->>'check_state' IS DISTINCT FROM 'declared_no_invoice' OR p->>'check_date' IS DISTINCT FROM today::text
    OR p->'account_clear' IS DISTINCT FROM 'true'::jsonb
    OR NOT coalesce(p->>'ipc_hash'='' OR fee_private.hex64(p->>'ipc_hash'),false)
 THEN RAISE EXCEPTION 'Period review not admitted'; END IF;
 v:=(p->>'agreement_revision')::int;amount:=fee_private.amount_value(p->>'amount');
 PERFORM pg_advisory_xact_lock(hashtextextended(s,0));
 SELECT * INTO STRICT agr FROM fee_private.agreements WHERE scope_key=s FOR UPDATE;
 SELECT * INTO STRICT rev FROM fee_private.agreement_revisions WHERE scope_key=s AND revision=v;
 IF agr.current_revision<>v OR NOT rev.active OR d<rev.billing_from OR d<rev.base_month OR (rev.billing_to IS NOT NULL AND d>rev.billing_to)
    OR p->>'currency' IS DISTINCT FROM rev.currency OR (rev.rounding='PESO' AND amount<>trunc(amount))
    OR ((rev.adjustment='FIJO' OR d<rev.first_adjustment) AND (amount<>rev.base_amount OR p->>'ipc_hash' IS DISTINCT FROM ''))
    OR (rev.adjustment='IPC_TRIMESTRAL_COMPUESTO' AND d>=rev.first_adjustment AND NOT fee_private.hex64(p->>'ipc_hash'))
 THEN RAISE EXCEPTION 'Agreement or exact preview changed'; END IF;
 SELECT * INTO old FROM fee_private.periods WHERE period_key=k FOR UPDATE;
 PERFORM fee_private.assert_live(t);
 IF today<>(clock_timestamp() AT TIME ZONE 'America/Argentina/Buenos_Aires')::date THEN RAISE EXCEPTION 'Review date changed';END IF;
 IF old.period_key IS NOT NULL THEN
   IF old.scope_key<>s OR old.agreement_revision<>v OR old.preview_revision<>p->>'preview_revision' OR old.amount<>amount
      OR old.currency<>rev.currency OR old.ipc_hash<>p->>'ipc_hash' OR old.check_hash<>p->>'check_hash'
      OR old.check_date<>today OR old.check_state<>'declared_no_invoice' OR old.plan_state='hold'
   THEN RAISE EXCEPTION 'Period already reserved; reconcile exact revision'; END IF;
   RETURN k;
 END IF;
 INSERT INTO fee_private.periods(period_key,scope_key,issuer_cuit,receiver_cuit,service_period,agreement_revision,preview_revision,version,amount,currency,ipc_hash,check_state,check_date,check_hash,plan_state,planned_at,planned_by)
 VALUES(k,s,agr.issuer_cuit,agr.receiver_cuit,d,v,p->>'preview_revision',1,amount,rev.currency,p->>'ipc_hash','declared_no_invoice',today,p->>'check_hash','planned',clock_timestamp(),a);
 INSERT INTO fee_private.events VALUES(k,1,'planned',a,clock_timestamp(),p->>'preview_revision');
 PERFORM fee_private.assert_live(t);
 RETURN k;
END $$;

-- Explicit same-key re-review after a fresh declaration. Never reopen HOLD,
-- change the agreement/amount, or clear an external truth domain.
CREATE FUNCTION fee_private.revalidate_period(t text) RETURNS integer
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,fee_private AS $$
DECLARE a text;p jsonb;s text;d date;k text;today date;v int;amount numeric;
 agr fee_private.agreements%ROWTYPE; rev fee_private.agreement_revisions%ROWTYPE; old fee_private.periods%ROWTYPE;
BEGIN
 SELECT actor,payload INTO STRICT a,p FROM fee_private.consume(t,'revalidate');
 s:=p->>'scope_key';d:=fee_private.month_date(p->>'period');k:=fee_private.period_key(s,d);
 today:=(clock_timestamp() AT TIME ZONE 'America/Argentina/Buenos_Aires')::date;
 IF d>=date_trunc('month',today)::date OR NOT coalesce(p->>'agreement_revision' ~ '^[1-9][0-9]{0,7}$',false)
    OR NOT coalesce(p->>'expected_version' ~ '^[1-9][0-9]{0,7}$',false)
    OR NOT fee_private.hex64(p->>'preview_revision') OR NOT fee_private.hex64(p->>'check_hash')
    OR p->>'check_state' IS DISTINCT FROM 'declared_no_invoice' OR p->>'check_date' IS DISTINCT FROM today::text
    OR p->'account_clear' IS DISTINCT FROM 'true'::jsonb
    OR NOT coalesce(p->>'ipc_hash'='' OR fee_private.hex64(p->>'ipc_hash'),false)
 THEN RAISE EXCEPTION 'Fresh period review not admitted'; END IF;
 v:=(p->>'agreement_revision')::int;amount:=fee_private.amount_value(p->>'amount');
 PERFORM pg_advisory_xact_lock(hashtextextended(s,0));
 SELECT * INTO STRICT agr FROM fee_private.agreements WHERE scope_key=s FOR UPDATE;
 SELECT * INTO STRICT rev FROM fee_private.agreement_revisions WHERE scope_key=s AND revision=v;
 SELECT * INTO STRICT old FROM fee_private.periods WHERE period_key=k FOR UPDATE;
 PERFORM fee_private.assert_live(t);
 IF today<>(clock_timestamp() AT TIME ZONE 'America/Argentina/Buenos_Aires')::date THEN RAISE EXCEPTION 'Review date changed';END IF;
 IF old.scope_key<>s OR old.version<>(p->>'expected_version')::int
    OR agr.current_revision<>v OR old.agreement_revision<>v OR NOT rev.active
    OR d<rev.billing_from OR d<rev.base_month OR (rev.billing_to IS NOT NULL AND d>rev.billing_to)
    OR old.amount<>amount OR old.currency<>rev.currency OR p->>'currency' IS DISTINCT FROM old.currency
    OR p->>'ipc_hash' IS DISTINCT FROM old.ipc_hash
    OR old.check_date>today OR old.check_state<>'declared_no_invoice'
    OR old.plan_state NOT IN ('planned','review_approved')
    OR old.issue_state<>'unverified' OR old.send_state<>'unverified' OR old.payment_state<>'unverified'
    OR old.preview_revision=p->>'preview_revision' OR old.check_hash=p->>'check_hash'
 THEN RAISE EXCEPTION 'Exact reservation cannot be refreshed; reconcile without retry'; END IF;
 UPDATE fee_private.periods SET plan_state='planned',version=old.version+1,
   preview_revision=p->>'preview_revision',check_date=today,check_hash=p->>'check_hash'
 WHERE period_key=k;
 -- Prior approval timestamp/actor and immutable events remain; new plan is not approved.
 INSERT INTO fee_private.events VALUES(k,old.version+1,'revalidated',a,clock_timestamp(),p->>'preview_revision');
 PERFORM fee_private.assert_live(t);
 RETURN old.version+1;
END $$;

CREATE FUNCTION fee_private.approve_period(t text) RETURNS integer
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,fee_private AS $$
DECLARE a text;p jsonb;s text;d date;k text;today date; old fee_private.periods%ROWTYPE; agr fee_private.agreements%ROWTYPE;
BEGIN
 SELECT actor,payload INTO STRICT a,p FROM fee_private.consume(t,'approve');
 s:=p->>'scope_key';d:=fee_private.month_date(p->>'period');k:=fee_private.period_key(s,d);
 today:=(clock_timestamp() AT TIME ZONE 'America/Argentina/Buenos_Aires')::date;
 IF NOT coalesce(p->>'expected_version' ~ '^[1-9][0-9]{0,7}$',false) OR NOT coalesce(p->>'agreement_revision' ~ '^[1-9][0-9]{0,7}$',false)
    OR NOT fee_private.hex64(p->>'preview_revision') OR NOT fee_private.hex64(p->>'check_hash')
    OR p->>'check_date' IS DISTINCT FROM today::text OR p->'account_clear' IS DISTINCT FROM 'true'::jsonb
 THEN RAISE EXCEPTION 'Approval review not admitted'; END IF;
 PERFORM pg_advisory_xact_lock(hashtextextended(s,0));
 SELECT * INTO STRICT agr FROM fee_private.agreements WHERE scope_key=s FOR UPDATE;
 SELECT * INTO STRICT old FROM fee_private.periods WHERE period_key=k FOR UPDATE;
 PERFORM fee_private.assert_live(t);
 IF today<>(clock_timestamp() AT TIME ZONE 'America/Argentina/Buenos_Aires')::date THEN RAISE EXCEPTION 'Review date changed';END IF;
 IF old.scope_key<>s OR old.version<>(p->>'expected_version')::int OR old.agreement_revision<>(p->>'agreement_revision')::int
    OR agr.current_revision<>old.agreement_revision OR old.preview_revision<>p->>'preview_revision'
    OR old.check_date<>today OR old.check_hash IS DISTINCT FROM p->>'check_hash' OR old.check_state<>'declared_no_invoice' OR old.plan_state<>'planned'
    OR old.issue_state<>'unverified' OR old.send_state<>'unverified' OR old.payment_state<>'unverified'
 THEN RAISE EXCEPTION 'Approval review changed'; END IF;
 UPDATE fee_private.periods SET plan_state='review_approved',version=old.version+1,approved_at=clock_timestamp(),approved_by=a WHERE period_key=k;
 INSERT INTO fee_private.events VALUES(k,old.version+1,'review_approved',a,clock_timestamp(),old.preview_revision);
 PERFORM fee_private.assert_live(t);
 RETURN old.version+1;
END $$;

CREATE FUNCTION fee_private.hold_period(t text) RETURNS integer
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,fee_private AS $$
DECLARE a text;p jsonb;s text;d date;k text;today date;old fee_private.periods%ROWTYPE;
BEGIN
 SELECT actor,payload INTO STRICT a,p FROM fee_private.consume(t,'hold');
 s:=p->>'scope_key';d:=fee_private.month_date(p->>'period');k:=fee_private.period_key(s,d);
 today:=(clock_timestamp() AT TIME ZONE 'America/Argentina/Buenos_Aires')::date;
 IF NOT coalesce(p->>'expected_version' ~ '^[1-9][0-9]{0,7}$',false) OR NOT fee_private.hex64(p->>'check_hash')
    OR NOT coalesce(p->>'check_state' IN ('declared_original','declared_nc','uncertain'),false)
    OR p->>'check_date' IS DISTINCT FROM today::text
 THEN RAISE EXCEPTION 'Hold review not admitted'; END IF;
 PERFORM pg_advisory_xact_lock(hashtextextended(s,0));
 SELECT * INTO STRICT old FROM fee_private.periods WHERE period_key=k FOR UPDATE;
 PERFORM fee_private.assert_live(t);
 IF today<>(clock_timestamp() AT TIME ZONE 'America/Argentina/Buenos_Aires')::date THEN RAISE EXCEPTION 'Review date changed';END IF;
 IF old.scope_key<>s OR old.version<>(p->>'expected_version')::int THEN RAISE EXCEPTION 'Hold review changed'; END IF;
 UPDATE fee_private.periods SET plan_state='hold',version=old.version+1,check_state=p->>'check_state',check_date=today,check_hash=p->>'check_hash' WHERE period_key=k;
 INSERT INTO fee_private.events VALUES(k,old.version+1,'hold',a,clock_timestamp(),p->>'check_hash');
 PERFORM fee_private.assert_live(t);
 RETURN old.version+1;
END $$;

CREATE FUNCTION fee_private.read_agreement(t text) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,fee_private AS $$
DECLARE a text;p jsonb;r jsonb;
BEGIN
 SELECT actor,payload INTO STRICT a,p FROM fee_private.consume(t,'read_agreement');
 SELECT jsonb_build_object('revision',v.revision,'billing_from',v.billing_from,'billing_to',v.billing_to,'base_month',v.base_month,'base_amount',v.base_amount,'currency',v.currency,'adjustment',v.adjustment,'first_adjustment',v.first_adjustment,'lag_months',v.lag_months,'rounding',v.rounding,'active',v.active,'full_first_month',v.full_first_month)
 INTO r FROM fee_private.agreements g JOIN fee_private.agreement_revisions v ON g.scope_key=v.scope_key AND g.current_revision=v.revision WHERE g.scope_key=p->>'scope_key';
 PERFORM fee_private.assert_live(t);
 RETURN coalesce(r,'{}'::jsonb);
END $$;
CREATE FUNCTION fee_private.read_period(t text) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,fee_private AS $$
DECLARE a text;p jsonb;r jsonb;d date;
BEGIN
 SELECT actor,payload INTO STRICT a,p FROM fee_private.consume(t,'read_period');
 d:=fee_private.month_date(p->>'period');
 SELECT jsonb_build_object('period',to_char(v.service_period,'YYYY-MM'),'agreement_revision',v.agreement_revision,
   'current_agreement_revision',g.current_revision,'review_current',v.plan_state='review_approved' AND v.agreement_revision=g.current_revision AND v.check_date=(clock_timestamp() AT TIME ZONE 'America/Argentina/Buenos_Aires')::date,
   'version',v.version,'amount',v.amount,'currency',v.currency,'check_state',v.check_state,'check_date',v.check_date,'plan_state',v.plan_state,'issue_state',v.issue_state,'send_state',v.send_state,'payment_state',v.payment_state,'approved_at',v.approved_at)
 INTO r FROM fee_private.periods v JOIN fee_private.agreements g ON g.scope_key=v.scope_key WHERE v.scope_key=p->>'scope_key' AND v.service_period=d;
 PERFORM fee_private.assert_live(t);
 RETURN coalesce(r,'{}'::jsonb);
END $$;

REVOKE ALL ON SCHEMA fee_private FROM PUBLIC;
REVOKE ALL ON ALL TABLES IN SCHEMA fee_private FROM PUBLIC;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA fee_private FROM PUBLIC;
GRANT USAGE ON SCHEMA fee_private TO amhub_fee_authorizer,amhub_fee_agreement_runtime,amhub_fee_batch_runtime,amhub_fee_status_reader;
GRANT EXECUTE ON FUNCTION fee_private.issue_intent(text,text,text,jsonb),fee_private.redact_expired() TO amhub_fee_authorizer;
GRANT EXECUTE ON FUNCTION fee_private.revise_agreement(text) TO amhub_fee_agreement_runtime;
GRANT EXECUTE ON FUNCTION fee_private.reserve_period(text),fee_private.revalidate_period(text),fee_private.approve_period(text),fee_private.hold_period(text) TO amhub_fee_batch_runtime;
GRANT EXECUTE ON FUNCTION fee_private.read_agreement(text),fee_private.read_period(text) TO amhub_fee_status_reader;
COMMIT;
