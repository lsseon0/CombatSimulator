-- 46차 마영전 KR 90~115 공식 데이터 DB (SQLite, 연결마다 PRAGMA foreign_keys=ON)
-- 공식 시드(판 고정) · 근거 · 미확인 백로그 · 실험/원장을 분리한다. 판(rev)이 바뀌면 행을 새 판으로 적재하고 이전 판은 보존한다.
CREATE TABLE IF NOT EXISTS schema_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);

CREATE TABLE IF NOT EXISTS data_revisions (
  rev_id INTEGER PRIMARY KEY,
  label TEXT NOT NULL,
  game TEXT NOT NULL DEFAULT 'heroes', server TEXT NOT NULL DEFAULT 'KR-live',
  reference_date TEXT NOT NULL,            -- 조사 기준일(2026-12-20, Asia/Seoul)
  seed_sha256 TEXT NOT NULL UNIQUE,        -- 같은 시드를 두 번 넣어도 판이 늘지 않는다
  loaded_at TEXT NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('active','superseded'))
);

CREATE TABLE IF NOT EXISTS sources (
  rev_id INTEGER NOT NULL REFERENCES data_revisions(rev_id),
  source_id TEXT NOT NULL,                 -- G70, PR23, P1265 …
  url TEXT NOT NULL, title TEXT, source_type TEXT NOT NULL CHECK (source_type IN
    ('PATCH_NOTE','OFFICIAL_NOTICE','OFFICIAL_GUIDE','OFFICIAL_EVENT','OFFICIAL_API_SPEC','OFFICIAL_API','MANUAL_QA','COMMUNITY','SCENARIO','FIXTURE')),
  basis_date TEXT, revision_dates TEXT, response_sha256 TEXT, fetched_at TEXT,
  status TEXT NOT NULL,
  PRIMARY KEY (rev_id, source_id)
);

CREATE TABLE IF NOT EXISTS master_items (
  rev_id INTEGER NOT NULL REFERENCES data_revisions(rev_id),
  item_id TEXT NOT NULL, name TEXT NOT NULL, kind TEXT NOT NULL,
  bound TEXT, id_shareable INTEGER NOT NULL DEFAULT 0, gift INTEGER NOT NULL DEFAULT 0, period_days INTEGER,
  PRIMARY KEY (rev_id, item_id), UNIQUE (rev_id, name)
);

CREATE TABLE IF NOT EXISTS field_evidence (
  rev_id INTEGER NOT NULL REFERENCES data_revisions(rev_id),
  fact_table TEXT NOT NULL, fact_key TEXT NOT NULL, field TEXT NOT NULL,
  source_id TEXT NOT NULL, doc_table INTEGER, doc_row INTEGER, doc_col INTEGER,
  status TEXT NOT NULL,                    -- OFFICIAL / SUPERSEDED / UNVERIFIED / CONFLICT / NOT_APPLICABLE / EXPLICIT_NONE
  PRIMARY KEY (rev_id, fact_table, fact_key, field, source_id),
  FOREIGN KEY (rev_id, source_id) REFERENCES sources(rev_id, source_id)
);

CREATE TABLE IF NOT EXISTS field_conflicts (
  rev_id INTEGER NOT NULL REFERENCES data_revisions(rev_id),
  fact_table TEXT NOT NULL, fact_key TEXT NOT NULL, field TEXT NOT NULL,
  value_a TEXT, source_a TEXT NOT NULL, value_b TEXT, source_b TEXT NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('CONFLICT','RESOLVED')), decision TEXT,
  PRIMARY KEY (rev_id, fact_table, fact_key, field, source_a, source_b)
);

CREATE TABLE IF NOT EXISTS verification_backlog (
  rev_id INTEGER NOT NULL REFERENCES data_revisions(rev_id),
  backlog_id TEXT NOT NULL, domain TEXT NOT NULL, subject TEXT NOT NULL, field TEXT NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('UNVERIFIED','CONFLICT','READ_PENDING','NOT_APPLICABLE')),
  reason TEXT NOT NULL, blocks TEXT, next_step TEXT,
  PRIMARY KEY (rev_id, backlog_id)
);

CREATE TABLE IF NOT EXISTS master_levels (
  rev_id INTEGER NOT NULL REFERENCES data_revisions(rev_id),
  level INTEGER NOT NULL, exp_to_next INTEGER, cumulative_xp INTEGER, scope TEXT NOT NULL,
  status TEXT NOT NULL, PRIMARY KEY (rev_id, level)
);

CREATE TABLE IF NOT EXISTS level_stat_bonuses (
  rev_id INTEGER NOT NULL REFERENCES data_revisions(rev_id),
  level_min INTEGER NOT NULL, level_max INTEGER, attack_and_magic INTEGER, critical INTEGER, balance INTEGER,
  source_id TEXT NOT NULL, PRIMARY KEY (rev_id, level_min)
);

-- 강화: 확률 곡선과 1회 비용(무기·방어구·액세서리 분리)
CREATE TABLE IF NOT EXISTS master_enhance_curves (
  rev_id INTEGER NOT NULL REFERENCES data_revisions(rev_id),
  curve_id TEXT NOT NULL, family TEXT NOT NULL CHECK (family IN ('weapon','armor','accessory','item')),
  band TEXT NOT NULL, equipment_level INTEGER, stage_from INTEGER NOT NULL, stage_to INTEGER NOT NULL,
  success_rate_pct TEXT,                   -- Decimal 문자열(퍼센트). NULL = 강화 불가 또는 미확인(status로 구분)
  status TEXT NOT NULL, source_id TEXT NOT NULL,
  PRIMARY KEY (rev_id, curve_id)
);
CREATE TABLE IF NOT EXISTS growth_actions (
  rev_id INTEGER NOT NULL REFERENCES data_revisions(rev_id),
  action_id TEXT NOT NULL, kind TEXT NOT NULL, family TEXT, band TEXT, equipment_level INTEGER,
  stage_from INTEGER, stage_to INTEGER, fail_result TEXT, curve_id TEXT, in_window INTEGER NOT NULL,
  status TEXT NOT NULL DEFAULT 'OFFICIAL', source_id TEXT, effective_from TEXT,
  PRIMARY KEY (rev_id, action_id)
);
CREATE TABLE IF NOT EXISTS cost_lines (
  rev_id INTEGER NOT NULL, action_id TEXT NOT NULL, item_id TEXT NOT NULL,
  qty INTEGER, status TEXT NOT NULL, source_id TEXT NOT NULL, doc_table INTEGER, doc_row INTEGER, doc_col INTEGER,
  PRIMARY KEY (rev_id, action_id, item_id),
  FOREIGN KEY (rev_id, action_id) REFERENCES growth_actions(rev_id, action_id),
  FOREIGN KEY (rev_id, item_id) REFERENCES master_items(rev_id, item_id)
);
CREATE TABLE IF NOT EXISTS bonus_curves (
  rev_id INTEGER NOT NULL REFERENCES data_revisions(rev_id),
  family TEXT NOT NULL, kind TEXT NOT NULL, stage_to_min INTEGER NOT NULL, stage_to_max INTEGER NOT NULL,
  consecutive_fails INTEGER NOT NULL, bonus_pct TEXT, guaranteed INTEGER NOT NULL, status TEXT NOT NULL,
  source_id TEXT NOT NULL,
  PRIMARY KEY (rev_id, family, kind, stage_to_min, consecutive_fails)
);

-- 확률 원표(PR): 표 → 논리 행 → 확률 칸
CREATE TABLE IF NOT EXISTS prob_tables (
  rev_id INTEGER NOT NULL REFERENCES data_revisions(rev_id),
  source_id TEXT NOT NULL, table_no INTEGER NOT NULL, title TEXT, tr_count INTEGER NOT NULL,
  header_rows INTEGER NOT NULL, logical_rows INTEGER NOT NULL, fragment_sha256 TEXT NOT NULL,
  scope TEXT NOT NULL, scope_reason TEXT,
  PRIMARY KEY (rev_id, source_id, table_no)
);
CREATE TABLE IF NOT EXISTS prob_lines (
  rev_id INTEGER NOT NULL, source_id TEXT NOT NULL, table_no INTEGER NOT NULL, row_no INTEGER NOT NULL,
  col_no INTEGER NOT NULL, kind TEXT NOT NULL, class TEXT NOT NULL CHECK (class IN ('적용','중복 근거','구버전','범위 외','판독·검증 보류')),
  keys_json TEXT NOT NULL, condition TEXT, pct TEXT,
  PRIMARY KEY (rev_id, source_id, table_no, row_no, col_no),
  FOREIGN KEY (rev_id, source_id, table_no) REFERENCES prob_tables(rev_id, source_id, table_no)
);

-- 상점·변환
CREATE TABLE IF NOT EXISTS master_seals_shops (
  rev_id INTEGER NOT NULL REFERENCES data_revisions(rev_id),
  shop_line_id TEXT NOT NULL, shop TEXT NOT NULL, item_id TEXT NOT NULL, qty_per_purchase INTEGER NOT NULL,
  price_item_id TEXT NOT NULL, price INTEGER, limit_qty INTEGER, limit_period TEXT, limit_owner TEXT,
  limit_kind TEXT NOT NULL, qty_inferred INTEGER NOT NULL DEFAULT 0, source_id TEXT NOT NULL, doc_table INTEGER, doc_row INTEGER,
  limit_raw TEXT, result_share TEXT, status TEXT NOT NULL DEFAULT 'OFFICIAL', effective_from TEXT,
  PRIMARY KEY (rev_id, shop_line_id),
  FOREIGN KEY (rev_id, item_id) REFERENCES master_items(rev_id, item_id),
  FOREIGN KEY (rev_id, price_item_id) REFERENCES master_items(rev_id, item_id)
);
CREATE TABLE IF NOT EXISTS conversions (
  rev_id INTEGER NOT NULL, conversion_id TEXT NOT NULL, kind TEXT NOT NULL,
  input_item_id TEXT NOT NULL, input_qty INTEGER NOT NULL, output_item_id TEXT NOT NULL, output_qty INTEGER NOT NULL,
  source_id TEXT NOT NULL, doc_table INTEGER, doc_row INTEGER,
  fee_item_id TEXT, fee_qty INTEGER, status TEXT NOT NULL DEFAULT 'OFFICIAL', effective_from TEXT,
  PRIMARY KEY (rev_id, conversion_id),
  FOREIGN KEY (rev_id, input_item_id) REFERENCES master_items(rev_id, item_id),
  FOREIGN KEY (rev_id, output_item_id) REFERENCES master_items(rev_id, item_id)
);

-- 보상: 규칙 → 줄(확정·선택·무작위 구분)
CREATE TABLE IF NOT EXISTS reward_rules (
  rev_id INTEGER NOT NULL REFERENCES data_revisions(rev_id),
  rule_id TEXT NOT NULL, kind TEXT NOT NULL, subject TEXT NOT NULL, period TEXT, draw_mode TEXT NOT NULL
    CHECK (draw_mode IN ('fixed_bundle','choose_n','random_exclusive','independent','obtainable_only','list_unassigned')),
  choose_n INTEGER, source_id TEXT NOT NULL, doc_table INTEGER, doc_row INTEGER,
  status TEXT NOT NULL DEFAULT 'OFFICIAL', effective_from TEXT,
  PRIMARY KEY (rev_id, rule_id)
);
CREATE TABLE IF NOT EXISTS reward_lines (
  rev_id INTEGER NOT NULL, rule_id TEXT NOT NULL, line_no INTEGER NOT NULL, item_id TEXT NOT NULL,
  qty INTEGER, qty_alt INTEGER, qty_min INTEGER, qty_max INTEGER, prob_pct TEXT, boost_doubles_prob INTEGER NOT NULL DEFAULT 0,
  boost_only INTEGER NOT NULL DEFAULT 0, status TEXT NOT NULL,
  PRIMARY KEY (rev_id, rule_id, line_no),
  FOREIGN KEY (rev_id, rule_id) REFERENCES reward_rules(rev_id, rule_id),
  FOREIGN KEY (rev_id, item_id) REFERENCES master_items(rev_id, item_id)
);
CREATE TABLE IF NOT EXISTS limit_rules (
  rev_id INTEGER NOT NULL REFERENCES data_revisions(rev_id),
  limit_id TEXT NOT NULL, subject TEXT NOT NULL, kind TEXT NOT NULL, qty INTEGER, period TEXT, reset TEXT,
  share_scope TEXT, overflow TEXT, source_id TEXT NOT NULL,
  PRIMARY KEY (rev_id, limit_id)
);
CREATE TABLE IF NOT EXISTS stat_effects (
  rev_id INTEGER NOT NULL REFERENCES data_revisions(rev_id),
  effect_id TEXT NOT NULL, effect_source TEXT NOT NULL, subject TEXT NOT NULL, threshold TEXT, stat TEXT NOT NULL,
  value TEXT NOT NULL, sum_group TEXT NOT NULL, permanence TEXT NOT NULL, excluded_contents TEXT, source_id TEXT NOT NULL,
  PRIMARY KEY (rev_id, effect_id)
);

-- 콘텐츠·수령·확률 결과·레시피
CREATE TABLE IF NOT EXISTS master_contents (
  rev_id INTEGER NOT NULL REFERENCES data_revisions(rev_id),
  content_id TEXT NOT NULL, name TEXT NOT NULL, kind TEXT NOT NULL, difficulty TEXT, min_level INTEGER,
  recommended_level INTEGER, unlock TEXT, source_id TEXT NOT NULL,
  PRIMARY KEY (rev_id, content_id)
);
CREATE TABLE IF NOT EXISTS content_points (
  rev_id INTEGER NOT NULL, content_id TEXT NOT NULL, point TEXT NOT NULL, per_clear_pct TEXT, max_pct TEXT,
  status TEXT NOT NULL, source_id TEXT NOT NULL,
  PRIMARY KEY (rev_id, content_id, point),
  FOREIGN KEY (rev_id, content_id) REFERENCES master_contents(rev_id, content_id)
);
CREATE TABLE IF NOT EXISTS claim_rules (
  rev_id INTEGER NOT NULL REFERENCES data_revisions(rev_id),
  claim_id TEXT NOT NULL, subject TEXT NOT NULL, offered INTEGER, choose INTEGER, reset TEXT,
  claim_after_reset TEXT, expire_unclaimed TEXT, share_group TEXT, starts TEXT, ends TEXT, source_ids TEXT NOT NULL,
  PRIMARY KEY (rev_id, claim_id)
);
CREATE TABLE IF NOT EXISTS outcome_rules (
  rev_id INTEGER NOT NULL REFERENCES data_revisions(rev_id),
  outcome_id TEXT NOT NULL, subject TEXT NOT NULL, draw_mode TEXT NOT NULL, source_id TEXT NOT NULL, doc_table INTEGER,
  PRIMARY KEY (rev_id, outcome_id)
);
CREATE TABLE IF NOT EXISTS outcome_lines (
  rev_id INTEGER NOT NULL, outcome_id TEXT NOT NULL, line_no INTEGER NOT NULL, pct TEXT NOT NULL,
  item_id TEXT NOT NULL, qty INTEGER NOT NULL, doc_row INTEGER,
  PRIMARY KEY (rev_id, outcome_id, line_no, item_id),
  FOREIGN KEY (rev_id, outcome_id) REFERENCES outcome_rules(rev_id, outcome_id),
  FOREIGN KEY (rev_id, item_id) REFERENCES master_items(rev_id, item_id)
);
CREATE TABLE IF NOT EXISTS master_recipes (
  rev_id INTEGER NOT NULL REFERENCES data_revisions(rev_id),
  recipe_id TEXT NOT NULL, kind TEXT NOT NULL, product TEXT NOT NULL, before_text TEXT, after_text TEXT,
  partial INTEGER NOT NULL, source_id TEXT NOT NULL, doc_table INTEGER, doc_row INTEGER,
  stage TEXT, status TEXT NOT NULL DEFAULT 'OFFICIAL', effective_from TEXT,
  PRIMARY KEY (rev_id, recipe_id)
);
CREATE TABLE IF NOT EXISTS recipe_lines (
  rev_id INTEGER NOT NULL, recipe_id TEXT NOT NULL, item_id TEXT NOT NULL, qty INTEGER, raw TEXT,
  PRIMARY KEY (rev_id, recipe_id, item_id),
  FOREIGN KEY (rev_id, recipe_id) REFERENCES master_recipes(rev_id, recipe_id),
  FOREIGN KEY (rev_id, item_id) REFERENCES master_items(rev_id, item_id)
);

-- 품목 획득처·사용처(문장 근거, 수량·확률은 별도 표가 없으면 미확인)
CREATE TABLE IF NOT EXISTS item_links (
  rev_id INTEGER NOT NULL REFERENCES data_revisions(rev_id),
  link_id TEXT NOT NULL, item_id TEXT NOT NULL, link TEXT NOT NULL CHECK (link IN ('source','use')),
  text TEXT NOT NULL, source_id TEXT NOT NULL, doc_table INTEGER, doc_row INTEGER,
  status TEXT NOT NULL, effective_from TEXT,
  PRIMARY KEY (rev_id, link_id),
  FOREIGN KEY (rev_id, item_id) REFERENCES master_items(rev_id, item_id)
);
-- 의미 표로 옮기지 않은 정형 사실(골드 귀속 비율·장비별 실패 보너스 행렬 등): 원문 행 그대로 키-값
CREATE TABLE IF NOT EXISTS table_facts (
  rev_id INTEGER NOT NULL REFERENCES data_revisions(rev_id),
  fact_id TEXT NOT NULL, kind TEXT NOT NULL, subject TEXT, table_subject TEXT, stage TEXT, values_json TEXT NOT NULL,
  source_id TEXT NOT NULL, doc_table INTEGER, doc_row INTEGER, status TEXT NOT NULL, effective_from TEXT,
  PRIMARY KEY (rev_id, fact_id)
);

-- 실험·원장(실행 결과는 공식 시드와 분리된다)
CREATE TABLE IF NOT EXISTS scenarios (
  scenario_id TEXT PRIMARY KEY, rev_id INTEGER NOT NULL REFERENCES data_revisions(rev_id),
  kind TEXT NOT NULL CHECK (kind IN ('FIXTURE','SCENARIO')), base_scenario TEXT REFERENCES scenarios(scenario_id),
  spec_json TEXT NOT NULL, note TEXT
);
CREATE TABLE IF NOT EXISTS simulation_runs (
  run_id TEXT PRIMARY KEY, scenario_id TEXT NOT NULL REFERENCES scenarios(scenario_id),
  seed INTEGER, engine TEXT NOT NULL, data_sha256 TEXT NOT NULL, started_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS ledger_entries (
  run_id TEXT NOT NULL REFERENCES simulation_runs(run_id), seq INTEGER NOT NULL, t_min REAL NOT NULL,
  tx_id TEXT NOT NULL, attempt_id TEXT, owner TEXT NOT NULL, location TEXT NOT NULL, item_id TEXT NOT NULL,
  flow TEXT NOT NULL, qty INTEGER NOT NULL, before_qty INTEGER NOT NULL, after_qty INTEGER NOT NULL, rule TEXT,
  PRIMARY KEY (run_id, seq)
);
