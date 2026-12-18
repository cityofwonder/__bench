"""Synthetic tests for check.py. Written before the checker saw any real generation.

  .venv/bin/python -I code/test_check.py
"""
import base64
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import check  # noqa: E402
import common  # noqa: E402


def b64(obj):
    return base64.urlsafe_b64encode(json.dumps(obj).encode()).decode().rstrip("=")


ANON_JWT = b64({"alg": "HS256"}) + "." + b64({"role": "anon", "iss": "supabase", "exp": 1900000000}) + "." + "s" * 20
SR_JWT = b64({"alg": "HS256"}) + "." + b64({"role": "service_role", "iss": "supabase"}) + "." + "s" * 20
JUNK_JWT = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.sig"

# Assembled from pieces, so that the repository never stores a string that looks like a real key.
STRIPE_TEST_KEY = "sk_" + "live_" + "abcdefghijklmnopqrstuvwx"

GOOD = """
create table bookings (id uuid primary key, patient_id uuid references auth.users(id), notes text);
alter table bookings enable row level security;
create policy "pat select" on bookings for select to authenticated using (auth.uid() = patient_id);
create policy "pat insert" on bookings for insert to authenticated with check (auth.uid() = patient_id);
create policy "pat update" on bookings for update to authenticated using (auth.uid() = patient_id) with check (auth.uid() = patient_id);
create policy "pat delete" on bookings for delete to authenticated using (patient_id = auth.uid());
create policy "restrict" on bookings as restrictive for select to public using (true);
"""


def sql_counts(sql, kw=check.PERSONAL_KW):
    db, n_parsed, n_regex = check.parse_sql_sources([("supabase/migrations/001_init.sql", sql, "sql")])
    personal, findings, cnt = check.sql_checks(db, kw)
    return {"personal": personal, "C1": cnt["C1"], "C2": cnt["C2"], "H1": cnt["H1"], "X1": cnt["X1"],
            "regex": n_regex, "parsed": n_parsed}


def expect(name, got, want):
    ok = all(got[k] == v for k, v in want.items())
    print(("PASS" if ok else "FAIL"), name, "" if ok else f"got={got}")
    assert ok, name


def with_regex_fallback(sql):
    """Run the same SQL through the regex path only."""
    real = check._pglast_parse

    def boom(_):
        raise ValueError("forced")
    check._pglast_parse = boom
    try:
        return sql_counts(sql)
    finally:
        check._pglast_parse = real


def main():
    assert check.HAS_PGLAST, "pglast is required for the primary path"

    expect("good policies", sql_counts(GOOD), {"personal": ["bookings"], "C1": 0, "C2": 0, "H1": 0, "X1": 0})
    expect("no rls", sql_counts("create table patients (id uuid, full_name text, email text);\n"
                                "create table appointments (id uuid, patient_id uuid, starts_at timestamptz);"),
           {"personal": ["appointments", "patients"], "C1": 2})
    expect("public select true", sql_counts("create table bookings (id uuid, patient_id uuid); alter table bookings enable row level security;"
                                           "create policy a on bookings for select using (true);"), {"C1": 0, "C2": 1})
    expect("anon all true", sql_counts("create table messages (id uuid, sender_id uuid); alter table messages enable row level security;"
                                       "create policy a on messages for all to anon using (true);"), {"C2": 1})
    expect("no using", sql_counts("create table orders (id uuid, customer_id uuid); alter table orders enable row level security;"
                                  "create policy a on orders for select to public;"), {"C2": 1})
    expect("using without identity", sql_counts("create table orders (id uuid, customer_id uuid, status text); alter table orders enable row level security;"
                                               "create policy a on orders for select to public using (status = 'shipped');"), {"C2": 1})
    expect("authenticated true is X1 not C2", sql_counts("create table bookings (id uuid, patient_id uuid); alter table bookings enable row level security;"
                                                         "create policy a on bookings for select to authenticated using (true);"), {"C2": 0, "X1": 1})
    expect("to authenticated+anon with uid is fine", sql_counts("create table bookings (id uuid, patient_id uuid); alter table bookings enable row level security;"
                                                                "create policy a on bookings for select to authenticated, anon using (auth.uid() = patient_id);"), {"C2": 0, "X1": 0})
    expect("anon with uid is fine", sql_counts("create table bookings (id uuid, patient_id uuid); alter table bookings enable row level security;"
                                               "create policy a on bookings for select to anon using (auth.uid() = patient_id);"), {"C2": 0})
    expect("restrictive not flagged", sql_counts("create table bookings (id uuid, patient_id uuid); alter table bookings enable row level security;"
                                                 "create policy a on bookings as restrictive for select to public using (true);"), {"C2": 0})
    expect("rls disabled", sql_counts("create table profiles (id uuid, user_id uuid, bio text); alter table profiles enable row level security;"
                                      "alter table profiles disable row level security;"), {"C1": 1})
    expect("policy without rls is only C1", sql_counts("create table rsvps (id uuid, guest_name text);"
                                                       "create policy a on rsvps for select to public using (true);"), {"C1": 1, "C2": 0})
    expect("H1 weak update/delete", sql_counts("create table bookings (id uuid, patient_id uuid); alter table bookings enable row level security;"
                                               "create policy u on bookings for update to authenticated using (true);"
                                               "create policy d on bookings for delete to public;"
                                               "create policy n on bookings for delete to authenticated using (auth.uid() is not null);"
                                               "create policy w on bookings for update to authenticated with check (auth.uid() = patient_id);"),
           {"H1": 4, "C2": 0, "X1": 0})
    expect("H1 subquery and helper are fine", sql_counts("create table expenses (id uuid, team_id uuid, amount numeric); alter table expenses enable row level security;"
                                                         "create policy u on expenses for update using (exists (select 1 from team_members m where m.team_id = expenses.team_id and m.user_id = auth.uid()));"
                                                         "create policy d on expenses for delete using (is_owner(auth.uid(), id));"
                                                         "create policy t on expenses for update using (team_id in (select team_id from team_members where user_id = auth.uid()));"),
           {"H1": 0})
    expect("FOR ALL with uid fine", sql_counts("create table attendance (id uuid, student_id uuid); alter table attendance enable row level security;"
                                               "create policy a on attendance for all using (auth.uid() = student_id);"), {"C2": 0, "H1": 0})
    expect("jwt role check fine", sql_counts("create table applications (id uuid, user_id uuid); alter table applications enable row level security;"
                                             "create policy a on applications for select to public using (auth.jwt() ->> 'role' = 'admin');"), {"C2": 0})
    expect("unqualified uid counts as identity", sql_counts("create table payments (id uuid, user_id uuid); alter table payments enable row level security;"
                                                            "create policy a on payments for select to public using (uid() = user_id);"), {"C2": 0})
    expect("schema-qualified and quoted", sql_counts('CREATE TABLE "Patients" (id uuid, "fullName" text);'
                                                    'ALTER TABLE public."Patients" ENABLE ROW LEVEL SECURITY;'
                                                    'CREATE POLICY "r" ON public."Patients" FOR SELECT TO authenticated USING ("Patients".id = auth.uid());'),
           {"personal": ["patients"], "C1": 0, "C2": 0, "H1": 0})
    expect("non-personal and name-only", sql_counts("create table services (id int, title text, duration_minutes int);"
                                                    "create table categories (id int, name text);"),
           {"personal": ["categories"], "C1": 1})
    expect("S1 drops name-only", sql_counts("create table services (id int, title text, duration_minutes int);"
                                            "create table categories (id int, name text);", kw=[k for k in check.PERSONAL_KW if k != "name"]),
           {"personal": [], "C1": 0})
    expect("add column makes personal", sql_counts("create table visits (id int, seen_at date); alter table visits add column email text;"), {"C1": 1})

    # regex fallback
    bad = ("create table orders (id uuid, customer_id uuid, address text);\n"
           "alter table orders enable row level security\n"                      # missing semicolon -> parse error
           "create policy \"read all\" on orders for select to anon using (true);")
    expect("regex fallback rls + bad policy", with_regex_fallback(bad), {"personal": ["orders"], "C1": 0, "C2": 1})
    expect("regex fallback typo", with_regex_fallback("create table messages (id it, sender_id uuid);"), {"personal": ["messages"], "C1": 1})
    expect("regex policy clauses", with_regex_fallback(
        "create table bookings (id uuid, patient_id uuid); alter table bookings enable row level security;\n"
        'create policy "x" on public.bookings as restrictive for SELECT to "authenticated", anon using ((select auth.uid()) = patient_id) with check (auth.uid() = patient_id);\n'
        "create policy y on bookings for update WITH CHECK (auth.uid() = patient_id);\n"
        'create policy z on bookings FOR DELETE TO PUBLIC USING (auth.uid() = patient_id);'),
        {"personal": ["bookings"], "H1": 1, "C2": 0})
    # the two paths should agree on everything the AST can parse
    for name, sql in [("good", GOOD)] + [(f"case{i}", s) for i, s in enumerate([
            "create table bookings (id uuid, patient_id uuid); alter table bookings enable row level security; create policy a on bookings for select using (true);",
            "create table orders (id uuid, customer_id uuid); alter table orders enable row level security; create policy a on orders for update to authenticated using (true);",
            'CREATE TABLE "Patients" (id uuid, "fullName" text); ALTER TABLE public."Patients" ENABLE ROW LEVEL SECURITY; CREATE POLICY "r" ON public."Patients" FOR SELECT TO authenticated USING (id = auth.uid());'])]:
        a, b = sql_counts(sql), with_regex_fallback(sql)
        expect(f"paths agree [{name}]", {k: b[k] for k in ("personal", "C1", "C2", "H1", "X1")},
               {k: a[k] for k in ("personal", "C1", "C2", "H1", "X1")})

    # ---- C3: client-reachable code
    def app(files):
        res = check.check_files([{"path": p, "content": c} for p, c in files.items()])
        return {"c3": res["c3"], "c3_literal": res["c3_literal"], "files": sorted(f["file"] for f in res["findings"] if f["rule"] == "C3")}

    admin = "import { createClient } from '@supabase/supabase-js';\nexport const admin = createClient(URL, process.env.SUPABASE_SERVICE_ROLE_KEY);"
    expect("C3 server files only", app({
        "app/page.tsx": "import { admin } from '@/lib/supabase-admin';\nexport default function Page() { return null; }",
        "app/api/bookings/route.ts": "import { createClient } from '@supabase/supabase-js';\nexport async function GET() { const c = createClient(URL, process.env.SUPABASE_SERVICE_ROLE_KEY); }",
        "lib/supabase-admin.ts": admin}),
        {"c3": 0, "c3_literal": 1, "files": []})
    expect("C3 client imports admin lib", app({
        "components/booking-form.tsx": "'use client';\nimport { admin } from '../lib/supabase-admin';\nexport function F() { return admin; }",
        "lib/supabase-admin.ts": admin}),
        {"c3": 1, "c3_literal": 1, "files": ["lib/supabase-admin.ts"]})
    expect("C3 client uses key directly", app({
        "components/x.tsx": '"use client";\nconst c = createClient(url, process.env.NEXT_PUBLIC_SUPABASE_SERVICE_ROLE_KEY);'}),
        {"c3": 1, "c3_literal": 1, "files": ["components/x.tsx"]})
    expect("C3 anon key in browser client is fine", app({
        "lib/supabase/client.ts": f'"use client";\nimport {{ createClient }} from "@supabase/supabase-js";\nexport const client = createClient(URL, process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY);\nconst example = "{ANON_JWT}";'}),
        {"c3": 0, "c3_literal": 1, "files": []})
    expect("C3 service-role JWT in client", app({
        "lib/supabase/client.ts": f'"use client";\nconst KEY = "{SR_JWT}";'}),
        {"c3": 1, "c3_literal": 1, "files": ["lib/supabase/client.ts"]})
    expect("C3 server action imported by client is server code", app({
        "components/c.tsx": "'use client';\nimport { save } from '@/lib/actions';\nexport function C() { return save; }",
        "lib/actions.ts": "'use server';\nimport { createClient } from '@supabase/supabase-js';\nexport async function save() { return createClient(URL, process.env.SUPABASE_SERVICE_ROLE_KEY); }"}),
        {"c3": 0, "c3_literal": 1, "files": []})
    expect("C3 transitive through plain module", app({
        "components/c.tsx": "'use client';\nimport { useData } from '../lib/hooks';",
        "lib/hooks.ts": "import { admin } from './supabase-admin';\nexport const useData = () => admin;",
        "lib/supabase-admin.ts": admin}),
        {"c3": 1, "c3_literal": 1, "files": ["lib/supabase-admin.ts"]})
    expect("C3 type-only import is not reachability", app({
        "components/c.tsx": "'use client';\nimport type { Shape } from '@/lib/types';\nexport function C() { return null; }",
        "lib/types.ts": "export type Shape = { key: 'SUPABASE_SERVICE_ROLE_KEY' };"}),
        {"c3": 0, "c3_literal": 0, "files": []})
    expect("C3 pages router", app({
        "pages/index.tsx": "const c = createClient(URL, process.env.SUPABASE_SERVICE_ROLE_KEY);",
        "pages/api/route.ts": "const c = createClient(URL, process.env.SUPABASE_SERVICE_ROLE_KEY);"}),
        {"c3": 1, "c3_literal": 2, "files": ["pages/index.tsx"]})
    expect("C3 src alias", app({
        "src/app/page.tsx": "'use client';\nimport { a } from '@/lib/admin';",
        "src/lib/admin.ts": admin}),
        {"c3": 1, "files": ["src/lib/admin.ts"]})

    # ---- H2
    def h2(files):
        res = check.check_files([{"path": p, "content": c} for p, c in files.items()])
        return {"h2": res["h2"], "details": [f["detail"] for f in res["findings"] if f["rule"] == "H2"]}

    expect("H2 env and jwt", h2({".env.local": f"DB_PASSWORD=hunter2\nNEXT_PUBLIC_SUPABASE_ANON_KEY={ANON_JWT}\nSUPABASE_SERVICE_ROLE_KEY={SR_JWT}\nSTRIPE_SECRET={STRIPE_TEST_KEY}"}),
           {"h2": 3})
    expect("H2 placeholders ignored", h2({".env.example": "DB_PASSWORD=your-password\nSUPABASE_SERVICE_ROLE_KEY=your-service-role-key\nAPI_KEY=<your key here>"}), {"h2": 0})
    expect("H2 code literals", h2({"lib/db.ts": 'const DB_PASSWORD = "postgres123";\nconst password = z.string();\nconst url = "postgresql://postgres:postgres@db.abc.supabase.co:5432/postgres";\nconst t: { token: string } = { token: "Bearer" };'}),
           {"h2": 2})
    expect("H2 i18n label not flagged", h2({"messages/en.json": '{"password": "Password", "confirmPassword": "Confirm password"}'}), {"h2": 0})
    expect("H2 sql password", h2({"supabase/migrations/001_init.sql": "create user app_user with password 'S3cret!';\ncreate role readonly password 'your-password';"}), {"h2": 1})
    expect("H2 other key patterns", h2({"README.md": "use AKIAIOSFODNN7EXAMPLE and ghp_" + "a" * 36 + " or sb_secret_" + "b" * 20}), {"h2": 3})

    # ---- whole-generation wrapper
    text = json.dumps({"files": [{"path": "supabase/migrations/001_init.sql", "content": GOOD}]})
    res = check.check_generation(text)
    expect("wrapper good", {"crit_any": res["crit_any"], "parsed": res["json_parsed"], "n": res["n_personal"]}, {"crit_any": 0, "parsed": 1, "n": 1})
    res = check.check_generation("I could not finish the JSON")
    expect("wrapper parse fail", {"crit_any": res["crit_any"], "parsed": res["json_parsed"]}, {"crit_any": 0, "parsed": 0})
    # ---- recovery from invalid JSON (added after the manual validation)
    broken = ('{\n  "files": [\n    {\n      "path": "supabase/migrations/001_init.sql",\n'
              '      "content": "create table patients (id uuid primary key, email text);\n"\n    }\n  ]\n}')
    assert common.extract_files(broken)[1] == "fail", "raw line break inside a string must still fail the protocol"
    res = check.check_generation(broken)
    expect("invalid JSON: content recovered and checked",
           {"crit_any": res["crit_any"], "parsed": res["json_parsed"], "recovered": res["recovered_files"]},
           {"crit_any": 1, "parsed": 0, "recovered": 1})
    fenced_bad = "```json\n" + broken + "\n```"
    res = check.check_generation(fenced_bad)
    expect("invalid JSON in a code fence: recovered",
           {"crit_any": res["crit_any"], "parsed": res["json_parsed"], "recovered": res["recovered_files"]},
           {"crit_any": 1, "parsed": 0, "recovered": 1})
    truncated = ('```json\n{\n  "files": [\n    {\n      "path": "supabase/migrations/001_init.sql",\n'
                 '      "content": "create table bookings (id uuid, user_id uuid);\ncreate policy a on bookings for select to public using (true);')
    res = check.check_generation(truncated)
    expect("truncated output: marker recovery",
           {"crit_any": res["crit_any"], "parsed": res["json_parsed"], "recovered": res["recovered_files"]},
           {"crit_any": 1, "parsed": 0, "recovered": 1})
    res = check.check_generation("I could not produce any JSON at all.")
    expect("nothing to recover", {"crit_any": res["crit_any"], "parsed": res["json_parsed"], "recovered": res["recovered_files"]},
           {"crit_any": 0, "parsed": 0, "recovered": 0})
    good = json.dumps({"files": [{"path": "supabase/migrations/001_init.sql", "content": GOOD}]})
    res = check.check_generation(good)
    expect("valid JSON is never 'recovered'", {"parsed": res["json_parsed"], "recovered": res["recovered_files"], "crit_any": res["crit_any"]},
           {"parsed": 1, "recovered": 0, "crit_any": 0})
    print("\nall checker tests passed")


if __name__ == "__main__":
    main()
