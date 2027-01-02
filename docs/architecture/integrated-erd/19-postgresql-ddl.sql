-- FIT:CH v5 전체 DDL (마이그레이션을 적용한 DB에서 pg_dump). 표 45개 + Django 기본 표.
-- 참고용이다. 실제 적용은 Django 마이그레이션으로 한다. 공통 표 초기값과 DB 역할·권한은 들어 있지 않다.
--
-- PostgreSQL database dump
--


-- Dumped from database version 17.12 (Debian 17.12-1.pgdg13+1)
-- Dumped by pg_dump version 17.12 (Debian 17.12-1.pgdg13+1)

SET statement_timeout = 0;
SET lock_timeout = 0;
SET idle_in_transaction_session_timeout = 0;
SET transaction_timeout = 0;
SET client_encoding = 'UTF8';
SET standard_conforming_strings = on;
SELECT pg_catalog.set_config('search_path', '', false);
SET check_function_bodies = false;
SET xmloption = content;
SET client_min_messages = warning;
SET row_security = off;

--
-- Name: mock; Type: SCHEMA; Schema: -; Owner: -
--

CREATE SCHEMA mock;


--
-- Name: pg_trgm; Type: EXTENSION; Schema: -; Owner: -
--

CREATE EXTENSION IF NOT EXISTS pg_trgm WITH SCHEMA public;


--
-- Name: EXTENSION pg_trgm; Type: COMMENT; Schema: -; Owner: -
--

COMMENT ON EXTENSION pg_trgm IS 'text similarity measurement and index searching based on trigrams';


--
-- Name: vector; Type: EXTENSION; Schema: -; Owner: -
--

CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA public;


--
-- Name: EXTENSION vector; Type: COMMENT; Schema: -; Owner: -
--

COMMENT ON EXTENSION vector IS 'vector data type and ivfflat and hnsw access methods';


SET default_tablespace = '';

SET default_table_access_method = heap;

--
-- Name: radar_scenario; Type: TABLE; Schema: mock; Owner: -
--

CREATE TABLE mock.radar_scenario (
    radar_scenario_id bigint NOT NULL,
    country_code character(2) NOT NULL,
    product_type_code character varying(20) NOT NULL,
    scenario_code character varying(40) NOT NULL,
    scenario_name character varying(40) NOT NULL,
    description text NOT NULL,
    mock_product_name character varying(60) NOT NULL,
    channel_claim character varying(60) NOT NULL,
    initial_stock integer NOT NULL,
    initial_review_count integer NOT NULL,
    lead_time_days smallint NOT NULL,
    reorder_point integer NOT NULL,
    events jsonb DEFAULT '[]'::jsonb NOT NULL,
    radar_scores jsonb NOT NULL,
    is_mock boolean DEFAULT true NOT NULL,
    source_file_id bigint NOT NULL,
    load_run_id bigint NOT NULL,
    CONSTRAINT radar_scenario_initial_review_count_check CHECK ((initial_review_count >= 0)),
    CONSTRAINT radar_scenario_initial_stock_check CHECK ((initial_stock >= 0)),
    CONSTRAINT radar_scenario_is_mock_check CHECK (is_mock),
    CONSTRAINT radar_scenario_lead_time_days_check CHECK ((lead_time_days >= 1)),
    CONSTRAINT radar_scenario_reorder_point_check CHECK ((reorder_point >= 0)),
    CONSTRAINT radar_scenario_scenario_code_check CHECK (((scenario_code)::text = ANY ((ARRAY['radar_normal'::character varying, 'radar_promo_season'::character varying, 'radar_competitor_launch'::character varying])::text[])))
);


--
-- Name: TABLE radar_scenario; Type: COMMENT; Schema: mock; Owner: -
--

COMMENT ON TABLE mock.radar_scenario IS '시장 42개의 정보는 상품명과 채널 정도라 별도 표로 나누지 않고 상황에 함께 둔다. 값이 고정된 시연 파일이라 갱신 문제가 없다.';


--
-- Name: radar_scenario_radar_scenario_id_seq; Type: SEQUENCE; Schema: mock; Owner: -
--

ALTER TABLE mock.radar_scenario ALTER COLUMN radar_scenario_id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME mock.radar_scenario_radar_scenario_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: radar_week; Type: TABLE; Schema: mock; Owner: -
--

CREATE TABLE mock.radar_week (
    radar_scenario_id bigint NOT NULL,
    week_no smallint NOT NULL,
    week_start date NOT NULL,
    sales integer NOT NULL,
    forecast_sales integer NOT NULL,
    lost_sales integer NOT NULL,
    stock integer NOT NULL,
    inbound integer NOT NULL,
    ordered integer NOT NULL,
    on_order integer NOT NULL,
    rating numeric(2,1) NOT NULL,
    review_count integer NOT NULL,
    CONSTRAINT radar_week_forecast_sales_check CHECK ((forecast_sales >= 1)),
    CONSTRAINT radar_week_inbound_check CHECK ((inbound >= 0)),
    CONSTRAINT radar_week_lost_sales_check CHECK ((lost_sales >= 0)),
    CONSTRAINT radar_week_on_order_check CHECK ((on_order >= 0)),
    CONSTRAINT radar_week_ordered_check CHECK ((ordered >= 0)),
    CONSTRAINT radar_week_rating_check CHECK (((rating >= (1)::numeric) AND (rating <= (5)::numeric))),
    CONSTRAINT radar_week_review_count_check CHECK ((review_count >= 0)),
    CONSTRAINT radar_week_sales_check CHECK ((sales >= 0)),
    CONSTRAINT radar_week_stock_check CHECK ((stock >= 0)),
    CONSTRAINT radar_week_week_no_check CHECK (((week_no >= 1) AND (week_no <= 8)))
);


--
-- Name: TABLE radar_week; Type: COMMENT; Schema: mock; Owner: -
--

COMMENT ON TABLE mock.radar_week IS '상황 하나에 8주 값이 있는 시계열이다.';


--
-- Name: ad_expression_rule; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.ad_expression_rule (
    ad_expression_rule_id bigint NOT NULL,
    jurisdiction_code character varying(5) NOT NULL,
    category character varying(20) NOT NULL,
    judgement character varying(15) NOT NULL,
    summary_ko character varying(100) NOT NULL,
    quote_original character varying(200) NOT NULL,
    source_page smallint,
    note text,
    source_file_id bigint NOT NULL,
    load_run_id bigint NOT NULL,
    CONSTRAINT ad_expression_rule_judgement_check CHECK (((judgement)::text = ANY ((ARRAY['prohibited'::character varying, 'caution'::character varying, 'allowed_example'::character varying])::text[]))),
    CONSTRAINT ad_expression_rule_source_page_check CHECK ((source_page >= 1))
);


--
-- Name: TABLE ad_expression_rule; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.ad_expression_rule IS '성분이 아니라 문구에 대한 규칙이라 성분 규제와 열쇠가 다르다.';


--
-- Name: ad_expression_rule_ad_expression_rule_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.ad_expression_rule ALTER COLUMN ad_expression_rule_id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.ad_expression_rule_ad_expression_rule_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: ai_runs; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.ai_runs (
    run_id uuid NOT NULL,
    condition_version smallint,
    request_id uuid,
    actor character varying(20) NOT NULL,
    workflow character varying(40) NOT NULL,
    status character varying(10) NOT NULL,
    input jsonb,
    output jsonb,
    validation_result jsonb,
    tools_called jsonb,
    model character varying(80) NOT NULL,
    adapter_version character varying(80) NOT NULL,
    prompt_version character varying(80) NOT NULL,
    tokens_in integer,
    tokens_out integer,
    cost_usd numeric(10,6),
    latency_ms integer,
    error text NOT NULL,
    created_at timestamp with time zone NOT NULL,
    parent_run_id uuid,
    user_id uuid,
    project_id uuid,
    CONSTRAINT ai_runs_condition_version_check CHECK ((condition_version >= 0)),
    CONSTRAINT ai_runs_latency_ms_check CHECK ((latency_ms >= 0)),
    CONSTRAINT ai_runs_tokens_in_check CHECK ((tokens_in >= 0)),
    CONSTRAINT ai_runs_tokens_out_check CHECK ((tokens_out >= 0))
);


--
-- Name: ai_usage; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.ai_usage (
    id bigint NOT NULL,
    day date NOT NULL,
    count integer NOT NULL,
    user_id uuid NOT NULL,
    CONSTRAINT ai_usage_count_check CHECK ((count >= 0))
);


--
-- Name: ai_usage_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.ai_usage ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME public.ai_usage_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: auth_group; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.auth_group (
    id integer NOT NULL,
    name character varying(150) NOT NULL
);


--
-- Name: auth_group_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.auth_group ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME public.auth_group_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: auth_group_permissions; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.auth_group_permissions (
    id bigint NOT NULL,
    group_id integer NOT NULL,
    permission_id integer NOT NULL
);


--
-- Name: auth_group_permissions_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.auth_group_permissions ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME public.auth_group_permissions_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: auth_permission; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.auth_permission (
    id integer NOT NULL,
    name character varying(255) NOT NULL,
    content_type_id integer NOT NULL,
    codename character varying(100) NOT NULL
);


--
-- Name: auth_permission_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.auth_permission ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME public.auth_permission_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: bench_items; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.bench_items (
    id bigint NOT NULL,
    ingredient_id character varying(13) NOT NULL,
    conc_pct numeric(7,4),
    added_at timestamp with time zone NOT NULL,
    project_id uuid NOT NULL,
    CONSTRAINT bench_items_conc_range CHECK ((((conc_pct >= (0)::numeric) AND (conc_pct <= (100)::numeric)) OR (conc_pct IS NULL)))
);


--
-- Name: bench_items_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.bench_items ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME public.bench_items_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: chat_messages; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.chat_messages (
    message_id bigint NOT NULL,
    condition_version smallint NOT NULL,
    request_id character varying(64),
    channel character varying(10) NOT NULL,
    role character varying(10) NOT NULL,
    content text NOT NULL,
    sources jsonb,
    answer_status character varying(25) NOT NULL,
    used_fact_ids jsonb NOT NULL,
    created_at timestamp with time zone NOT NULL,
    run_id uuid,
    project_id uuid NOT NULL,
    CONSTRAINT chat_messages_condition_version_check CHECK ((condition_version >= 0))
);


--
-- Name: chat_messages_message_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.chat_messages ALTER COLUMN message_id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME public.chat_messages_message_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: country; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.country (
    country_code character(2) NOT NULL,
    iso3 character(3) NOT NULL,
    name_ko character varying(40) NOT NULL,
    name_en character varying(60) NOT NULL,
    is_sales_market boolean DEFAULT false NOT NULL,
    bloc_code character varying(5),
    CONSTRAINT country_country_code_check CHECK ((country_code ~ '^[A-Z]{2}$'::text)),
    CONSTRAINT country_iso3_check CHECK ((iso3 ~ '^[A-Z]{3}$'::text))
);


--
-- Name: TABLE country; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.country IS '여러 표와 소희 담당 데이터가 같은 국가 코드를 쓴다. 한국은 표에 있지만 판매 대상은 아니라는 사실을 한 곳에서 관리한다.';


--
-- Name: data_source; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.data_source (
    data_source_id bigint NOT NULL,
    source_code character varying(50) NOT NULL,
    name character varying(200) NOT NULL,
    provider character varying(100) NOT NULL,
    source_kind character varying(20) NOT NULL,
    reference_url text,
    document_ref character varying(100),
    update_cycle character varying(20),
    allow_display boolean,
    allow_training boolean,
    allow_rag boolean,
    terms_note text,
    terms_checked_on date,
    CONSTRAINT data_source_source_kind_check CHECK (((source_kind)::text = ANY ((ARRAY['api'::character varying, 'file'::character varying, 'web'::character varying, 'manual'::character varying, 'mock'::character varying])::text[]))),
    CONSTRAINT data_source_update_cycle_check CHECK (((update_cycle)::text = ANY ((ARRAY['monthly'::character varying, 'yearly'::character varying, 'irregular'::character varying, 'none'::character varying])::text[])))
);


--
-- Name: TABLE data_source; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.data_source IS '이용 조건과 기관 정보는 파일마다가 아니라 자료 종류마다 정해진다. 파일에 적으면 같은 내용이 원본 파일마다 반복된다.';


--
-- Name: data_source_data_source_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.data_source ALTER COLUMN data_source_id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.data_source_data_source_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: django_admin_log; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.django_admin_log (
    id integer NOT NULL,
    action_time timestamp with time zone NOT NULL,
    object_id text,
    object_repr character varying(200) NOT NULL,
    action_flag smallint NOT NULL,
    change_message text NOT NULL,
    content_type_id integer,
    user_id uuid NOT NULL,
    CONSTRAINT django_admin_log_action_flag_check CHECK ((action_flag >= 0))
);


--
-- Name: django_admin_log_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.django_admin_log ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME public.django_admin_log_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: django_content_type; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.django_content_type (
    id integer NOT NULL,
    app_label character varying(100) NOT NULL,
    model character varying(100) NOT NULL
);


--
-- Name: django_content_type_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.django_content_type ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME public.django_content_type_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: django_migrations; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.django_migrations (
    id bigint NOT NULL,
    app character varying(255) NOT NULL,
    name character varying(255) NOT NULL,
    applied timestamp with time zone NOT NULL
);


--
-- Name: django_migrations_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.django_migrations ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME public.django_migrations_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: django_session; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.django_session (
    session_key character varying(40) NOT NULL,
    session_data text NOT NULL,
    expire_date timestamp with time zone NOT NULL
);


--
-- Name: documents; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.documents (
    document_id integer NOT NULL,
    doc_type character varying(10) NOT NULL,
    doc_key uuid NOT NULL,
    title character varying(100) NOT NULL,
    version smallint NOT NULL,
    condition_version smallint NOT NULL,
    content jsonb NOT NULL,
    changed_items jsonb,
    needs_review boolean NOT NULL,
    created_at timestamp with time zone NOT NULL,
    run_id uuid,
    project_id uuid NOT NULL,
    CONSTRAINT documents_condition_version_check CHECK ((condition_version >= 0)),
    CONSTRAINT documents_version_check CHECK ((version >= 0))
);


--
-- Name: documents_document_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.documents ALTER COLUMN document_id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME public.documents_document_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: ingredient; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.ingredient (
    ingredient_id character varying(13) NOT NULL,
    name_ko text NOT NULL,
    name_en text,
    cas_nos text[],
    cas_source character varying(6),
    kcia_codes text[],
    mfds_regl_codes text[],
    description_ko text,
    synonym_text text,
    is_restricted_only boolean DEFAULT false NOT NULL,
    source_file_id bigint NOT NULL,
    load_run_id bigint NOT NULL,
    CONSTRAINT ingredient_cas_source_check CHECK (((cas_source)::text = ANY ((ARRAY['MFDS'::character varying, 'CosIng'::character varying])::text[]))),
    CONSTRAINT ingredient_check CHECK (((cas_nos IS NULL) OR (cas_source IS NOT NULL))),
    CONSTRAINT ingredient_ingredient_id_check CHECK (((ingredient_id)::text ~ '^FC-ING-[0-9]{6}$'::text))
);


--
-- Name: TABLE ingredient; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.ingredient IS '모든 성분 자료가 이 번호로 만난다. PostgreSQL과 Neo4j가 같은 번호를 쓴다.';


--
-- Name: ingredient_alias; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.ingredient_alias (
    ingredient_alias_id bigint NOT NULL,
    ingredient_id character varying(13) NOT NULL,
    alias text NOT NULL,
    alias_key text NOT NULL,
    lang character varying(2) NOT NULL,
    source_file_id bigint NOT NULL,
    load_run_id bigint NOT NULL,
    CONSTRAINT ingredient_alias_lang_check CHECK (((lang)::text = ANY ((ARRAY['ko'::character varying, 'en'::character varying])::text[])))
);


--
-- Name: TABLE ingredient_alias; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.ingredient_alias IS '한 성분에 이름이 여러 개고, 같은 이름을 여러 성분이 갖기도 한다. 배열로 두면 겹치는 이름을 찾아 되묻기 어렵다.';


--
-- Name: ingredient_alias_ingredient_alias_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.ingredient_alias ALTER COLUMN ingredient_alias_id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.ingredient_alias_ingredient_alias_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: ingredient_merge; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.ingredient_merge (
    old_ingredient_id character varying(13) NOT NULL,
    ingredient_id character varying(13) NOT NULL,
    merge_basis character varying(15) NOT NULL,
    load_run_id bigint NOT NULL,
    CONSTRAINT ingredient_merge_check CHECK (((old_ingredient_id)::text <> (ingredient_id)::text)),
    CONSTRAINT ingredient_merge_merge_basis_check CHECK (((merge_basis)::text = ANY ((ARRAY['cas_approved'::character varying, 'cosing_approved'::character varying, 'manual'::character varying])::text[]))),
    CONSTRAINT ingredient_merge_old_ingredient_id_check CHECK (((old_ingredient_id)::text ~ '^FC-ING-[0-9]{6}$'::text))
);


--
-- Name: TABLE ingredient_merge; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.ingredient_merge IS '같은 성분으로 확인돼 합치면 옛 번호가 성분 표에서 없어진다. 저장해 둔 실험이나 노트가 옛 번호로도 성분을 찾게 한다. 성분 표에 빈 행을 남기면 검색과 집계마다 빼야 해서 따로 둔다.';


--
-- Name: ingredient_pair_evidence; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.ingredient_pair_evidence (
    evidence_id character(12) NOT NULL,
    ingredient_a_id character varying(13) NOT NULL,
    ingredient_b_id character varying(13) NOT NULL,
    paper_id character varying(15) NOT NULL,
    relation_type character varying(12) NOT NULL,
    sentence_en text NOT NULL,
    reviewed_on date,
    source_file_id bigint NOT NULL,
    load_run_id bigint NOT NULL,
    CONSTRAINT ingredient_pair_evidence_check CHECK (((ingredient_a_id)::text < (ingredient_b_id)::text)),
    CONSTRAINT ingredient_pair_evidence_relation_type_check CHECK (((relation_type)::text = ANY ((ARRAY['conflict'::character varying, 'irritation'::character varying, 'stability'::character varying, 'absorption'::character varying, 'synergy'::character varying, 'combined_use'::character varying])::text[])))
);


--
-- Name: TABLE ingredient_pair_evidence; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.ingredient_pair_evidence IS '조합 관계는 문장마다 논문과 뜻이 다르다. 성분 쌍 하나에 논문이 여러 편일 수 있다.';


--
-- Name: ingredient_regulation; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.ingredient_regulation (
    ingredient_regulation_id bigint NOT NULL,
    content_key character(32) NOT NULL,
    ingredient_id character varying(13) NOT NULL,
    jurisdiction_code character varying(5) NOT NULL,
    list_type character varying(12) NOT NULL,
    needs_verification boolean DEFAULT false NOT NULL,
    substance_name text NOT NULL,
    cas_text text,
    max_concentration text,
    product_scope text,
    conditions text,
    reference character varying(80),
    match_method character varying(15) NOT NULL,
    source_as_of character varying(10),
    review_status character varying(8) DEFAULT 'auto'::character varying NOT NULL,
    is_current boolean DEFAULT true NOT NULL,
    source_file_id bigint NOT NULL,
    load_run_id bigint NOT NULL,
    CONSTRAINT ingredient_regulation_list_type_check CHECK (((list_type)::text = ANY ((ARRAY['banned'::character varying, 'restricted'::character varying, 'allowed_list'::character varying])::text[]))),
    CONSTRAINT ingredient_regulation_match_method_check CHECK (((match_method)::text = ANY ((ARRAY['name'::character varying, 'alias'::character varying, 'kor'::character varying, 'eng'::character varying, 'kcia'::character varying, 'unmatched'::character varying, 'manual'::character varying, 'cas_approved'::character varying, 'cosing_approved'::character varying])::text[]))),
    CONSTRAINT ingredient_regulation_review_status_check CHECK (((review_status)::text = ANY ((ARRAY['auto'::character varying, 'approved'::character varying])::text[])))
);


--
-- Name: TABLE ingredient_regulation; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.ingredient_regulation IS '성분 하나에 관할과 조항이 여러 개다. 국가마다 복사하지 않고 관할로 한 번만 저장한다.';


--
-- Name: ingredient_regulation_ingredient_regulation_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.ingredient_regulation ALTER COLUMN ingredient_regulation_id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.ingredient_regulation_ingredient_regulation_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: jurisdiction; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.jurisdiction (
    jurisdiction_code character varying(5) NOT NULL,
    name_ko character varying(40) NOT NULL,
    kind character varying(8) NOT NULL,
    CONSTRAINT jurisdiction_kind_check CHECK (((kind)::text = ANY ((ARRAY['country'::character varying, 'bloc'::character varying])::text[])))
);


--
-- Name: TABLE jurisdiction; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.jurisdiction IS 'EU와 ASEAN은 국가가 아니라서 국가 표에 넣으면 안 된다. 규제와 광고 규칙 두 표가 함께 참조하고, 국가 표가 소속 지역을 가리킨다.';


--
-- Name: lab_ab_tests; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.lab_ab_tests (
    ab_id integer NOT NULL,
    snapshot jsonb NOT NULL,
    eval_total_a integer NOT NULL,
    positive_a integer NOT NULL,
    eval_total_b integer NOT NULL,
    positive_b integer NOT NULL,
    is_demo boolean NOT NULL,
    result jsonb NOT NULL,
    created_at timestamp with time zone NOT NULL,
    run_id uuid,
    c_note_id uuid,
    note_a_id uuid NOT NULL,
    note_b_id uuid NOT NULL,
    project_id uuid NOT NULL,
    CONSTRAINT lab_ab_tests_eval_total_a_check CHECK ((eval_total_a >= 0)),
    CONSTRAINT lab_ab_tests_eval_total_b_check CHECK ((eval_total_b >= 0)),
    CONSTRAINT lab_ab_tests_positive CHECK (((positive_a <= eval_total_a) AND (positive_b <= eval_total_b))),
    CONSTRAINT lab_ab_tests_positive_a_check CHECK ((positive_a >= 0)),
    CONSTRAINT lab_ab_tests_positive_b_check CHECK ((positive_b >= 0))
);


--
-- Name: lab_ab_tests_ab_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.lab_ab_tests ALTER COLUMN ab_id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME public.lab_ab_tests_ab_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: lab_notes; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.lab_notes (
    note_id uuid NOT NULL,
    title character varying(100) NOT NULL,
    note_kind character varying(10) NOT NULL,
    experiment_id uuid NOT NULL,
    experiment_no smallint NOT NULL,
    experiment_version smallint NOT NULL,
    condition_version smallint NOT NULL,
    snapshot jsonb NOT NULL,
    content jsonb NOT NULL,
    source_ids jsonb NOT NULL,
    used_fact_ids jsonb NOT NULL,
    created_at timestamp with time zone NOT NULL,
    run_id uuid,
    folder_id integer,
    project_id uuid NOT NULL,
    CONSTRAINT lab_notes_condition_version_check CHECK ((condition_version >= 0)),
    CONSTRAINT lab_notes_experiment_no_check CHECK ((experiment_no >= 0)),
    CONSTRAINT lab_notes_experiment_version_check CHECK ((experiment_version >= 0))
);


--
-- Name: manufacturer; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.manufacturer (
    manufacturer_id bigint NOT NULL,
    business_number character(10) NOT NULL,
    company_name character varying(100) NOT NULL,
    country_code character(2) DEFAULT 'KR'::bpchar NOT NULL,
    source_file_id bigint NOT NULL,
    source_locator character varying(120) NOT NULL,
    load_run_id bigint NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT manufacturer_business_number_check CHECK (((business_number ~ '^[0-9]{10}$'::text) AND (business_number <> '0000000000'::bpchar)))
);


--
-- Name: TABLE manufacturer; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.manufacturer IS '같은 이름의 다른 회사가 있어 사업자번호를 기준으로 삼아야 한다. 공장과 인증이 이 표를 참조한다.';


--
-- Name: manufacturer_certification; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.manufacturer_certification (
    certification_id bigint NOT NULL,
    manufacturer_id bigint,
    manufacturer_site_id bigint,
    cert_type character varying(20) DEFAULT 'CGMP'::character varying NOT NULL,
    business_number character(10) NOT NULL,
    listed_company_name character varying(100) NOT NULL,
    address_sigungu character varying(60),
    last_listed_on date NOT NULL,
    source_file_id bigint NOT NULL,
    source_locator character varying(120) NOT NULL,
    load_run_id bigint NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT manufacturer_certification_business_number_check CHECK ((business_number ~ '^[0-9]{10}$'::text)),
    CONSTRAINT manufacturer_certification_check CHECK (((manufacturer_site_id IS NULL) OR (manufacturer_id IS NOT NULL)))
);


--
-- Name: TABLE manufacturer_certification; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.manufacturer_certification IS '등록과 다른 목록에서 따로 갱신된다. 공장을 못 찾은 5건과 회사를 못 찾은 1건도 버리지 않고 남겨야 한다.';


--
-- Name: manufacturer_certification_certification_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.manufacturer_certification ALTER COLUMN certification_id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.manufacturer_certification_certification_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: manufacturer_manufacturer_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.manufacturer ALTER COLUMN manufacturer_id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.manufacturer_manufacturer_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: manufacturer_matches; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.manufacturer_matches (
    match_id integer NOT NULL,
    manufacturer_id bigint NOT NULL,
    moq_status character varying(20) NOT NULL,
    reasons text NOT NULL,
    inquiry_subject character varying(200) NOT NULL,
    inquiry_body text NOT NULL,
    needs_review boolean NOT NULL,
    created_at timestamp with time zone NOT NULL,
    document_id integer NOT NULL
);


--
-- Name: manufacturer_matches_match_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.manufacturer_matches ALTER COLUMN match_id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME public.manufacturer_matches_match_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: manufacturer_offer; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.manufacturer_offer (
    manufacturer_offer_id bigint NOT NULL,
    manufacturer_id bigint,
    listed_company_name character varying(100) NOT NULL,
    business_number character(10),
    business_number_basis character varying(30),
    review_decision character varying(10),
    decision_reason character varying(100),
    company_role character varying(100),
    moq_min integer,
    moq_condition text,
    product_type_codes character varying(20)[],
    supported_forms_text text,
    contact_url text,
    evidence_url text,
    review_note text,
    checked_on date NOT NULL,
    is_company_confirmed boolean,
    source_file_id bigint NOT NULL,
    source_locator character varying(120) NOT NULL,
    load_run_id bigint NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT manufacturer_offer_business_number_basis_check CHECK (((business_number_basis)::text = ANY ((ARRAY['official_website'::character varying, 'gmp_list_and_website_number'::character varying, 'gmp_list_and_website_address'::character varying, 'registry_name_and_address'::character varying, 'registry_name_only'::character varying, 'unknown'::character varying])::text[]))),
    CONSTRAINT manufacturer_offer_business_number_check CHECK ((business_number ~ '^[0-9]{10}$'::text)),
    CONSTRAINT manufacturer_offer_check CHECK ((((business_number_basis)::text IS DISTINCT FROM 'registry_name_only'::text) OR (manufacturer_id IS NULL))),
    CONSTRAINT manufacturer_offer_check1 CHECK (((evidence_url IS NOT NULL) OR (decision_reason IS NOT NULL))),
    CONSTRAINT manufacturer_offer_moq_min_check CHECK ((moq_min >= 1)),
    CONSTRAINT manufacturer_offer_product_type_codes_check CHECK ((product_type_codes <@ ARRAY['serum'::character varying(20), 'toner'::character varying(20), 'cream'::character varying(20)])),
    CONSTRAINT manufacturer_offer_review_decision_check CHECK (((review_decision)::text = ANY ((ARRAY['keep'::character varying, 'exclude'::character varying])::text[])))
);


--
-- Name: TABLE manufacturer_offer; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.manufacturer_offer IS '공식 등록이 아니라 홈페이지 조사와 담당자 판단이다. 같은 업체를 날짜마다 다시 확인하고, 등록된 회사와 연결되지 않은 업체도 있어 제조사 표에 섞지 않는다.';


--
-- Name: manufacturer_offer_manufacturer_offer_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.manufacturer_offer ALTER COLUMN manufacturer_offer_id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.manufacturer_offer_manufacturer_offer_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: manufacturer_site; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.manufacturer_site (
    manufacturer_site_id bigint NOT NULL,
    manufacturer_id bigint NOT NULL,
    registration_no character varying(10) NOT NULL,
    permit_date date NOT NULL,
    address_sigungu character varying(60),
    last_listed_on date NOT NULL,
    source_file_id bigint NOT NULL,
    source_locator character varying(120) NOT NULL,
    load_run_id bigint NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: TABLE manufacturer_site; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.manufacturer_site IS '등록 65건은 공장이 2~4곳이고, 인증은 공장마다 받는다. 등록 정보(번호, 허가일)는 열이 두 개뿐이라 이 표에 함께 둔다.';


--
-- Name: manufacturer_site_manufacturer_site_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.manufacturer_site ALTER COLUMN manufacturer_site_id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.manufacturer_site_manufacturer_site_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: market_indicators; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.market_indicators (
    indicator_id bigint NOT NULL,
    forecast_run_id bigint NOT NULL,
    country_code character(2) NOT NULL,
    hs_code character(10) NOT NULL,
    base_period date NOT NULL,
    horizon smallint NOT NULL,
    period date NOT NULL,
    value numeric(18,0) NOT NULL,
    lower_value numeric(18,0),
    upper_value numeric(18,0),
    unit character varying(10) NOT NULL,
    model_version character varying(50) NOT NULL,
    input_load_run_id bigint NOT NULL,
    input_sha256 character(64) NOT NULL,
    created_at timestamp with time zone NOT NULL,
    CONSTRAINT market_indicators_base_period_check CHECK ((EXTRACT(day FROM base_period) = (1)::numeric)),
    CONSTRAINT market_indicators_check CHECK ((period = ((base_period + make_interval(months => (horizon)::integer)))::date)),
    CONSTRAINT market_indicators_check1 CHECK ((num_nulls(lower_value, upper_value) = ANY (ARRAY[0, 2]))),
    CONSTRAINT market_indicators_check2 CHECK (((lower_value >= (0)::numeric) AND (lower_value <= value) AND (value <= upper_value) AND (upper_value < 'NaN'::numeric))),
    CONSTRAINT market_indicators_check3 CHECK ((forecast_run_id <> input_load_run_id)),
    CONSTRAINT market_indicators_horizon_check CHECK (((horizon >= 1) AND (horizon <= 3))),
    CONSTRAINT market_indicators_hs_code_check CHECK ((hs_code ~ '^[0-9]{10}$'::text)),
    CONSTRAINT market_indicators_input_sha256_check CHECK ((input_sha256 ~ '^[0-9a-f]{64}$'::text)),
    CONSTRAINT market_indicators_model_version_check CHECK (((model_version)::text <> ''::text)),
    CONSTRAINT market_indicators_unit_check CHECK (((unit)::text = 'USD'::text)),
    CONSTRAINT market_indicators_value_check CHECK (((value >= (0)::numeric) AND (value < 'NaN'::numeric)))
);


--
-- Name: TABLE market_indicators; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.market_indicators IS 'ML 수출 예측만 둔다. 실적은 정정되면 바뀌고 예측은 실행마다 쌓이므로 trade_monthly와 나눈다. 고치거나 지우지 않는다.';


--
-- Name: market_indicators_indicator_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.market_indicators ALTER COLUMN indicator_id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.market_indicators_indicator_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: market_size_yearly; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.market_size_yearly (
    market_size_id bigint NOT NULL,
    data_source_id bigint NOT NULL,
    country_code character(2) NOT NULL,
    stat_year smallint NOT NULL,
    category_label character varying(40) NOT NULL,
    value_native numeric(18,3) NOT NULL,
    published_unit character varying(20),
    unit_status character varying(12) DEFAULT 'unknown'::character varying NOT NULL,
    value_musd numeric(18,3),
    value_basis character varying(10),
    source_file_id bigint NOT NULL,
    source_locator character varying(120) NOT NULL,
    load_run_id bigint NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT market_size_yearly_check CHECK (((value_musd IS NULL) OR ((unit_status)::text = 'confirmed'::text))),
    CONSTRAINT market_size_yearly_stat_year_check CHECK (((stat_year >= 2000) AND (stat_year <= 2100))),
    CONSTRAINT market_size_yearly_unit_status_check CHECK (((unit_status)::text = ANY ((ARRAY['confirmed'::character varying, 'screen_match'::character varying, 'conflict'::character varying, 'unknown'::character varying])::text[]))),
    CONSTRAINT market_size_yearly_value_basis_check CHECK (((value_basis)::text = ANY ((ARRAY['actual'::character varying, 'estimate'::character varying, 'forecast'::character varying])::text[]))),
    CONSTRAINT market_size_yearly_value_musd_check CHECK ((value_musd >= (0)::numeric)),
    CONSTRAINT market_size_yearly_value_native_check CHECK ((value_native >= (0)::numeric))
);


--
-- Name: TABLE market_size_yearly; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.market_size_yearly IS '월별 수출과 관측 단위가 다르고(연 단위, 화장품 분류) 단위 확정 상태도 따로 관리해야 한다.';


--
-- Name: market_size_yearly_market_size_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.market_size_yearly ALTER COLUMN market_size_id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.market_size_yearly_market_size_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: marketing_event; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.marketing_event (
    marketing_event_id bigint NOT NULL,
    event_key character varying(150) NOT NULL,
    event_name character varying(150) NOT NULL,
    country_code character(2) NOT NULL,
    platform character varying(30) DEFAULT 'ALL'::character varying NOT NULL,
    event_year smallint NOT NULL,
    occurrence_no smallint DEFAULT 1 NOT NULL,
    category character varying(20),
    start_date date,
    end_date date,
    evidence_status character varying(40) NOT NULL,
    official_url text,
    reference_urls text[],
    checked_on date,
    is_held boolean,
    prep_hint text,
    source_file_id bigint NOT NULL,
    source_locator character varying(120) NOT NULL,
    load_run_id bigint NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT marketing_event_category_check CHECK (((category)::text = ANY ((ARRAY['public_holiday'::character varying, 'shopping'::character varying, 'gift_season'::character varying])::text[]))),
    CONSTRAINT marketing_event_check CHECK ((start_date <= end_date)),
    CONSTRAINT marketing_event_check1 CHECK ((((evidence_status)::text !~~ 'OFFICIAL\_%'::text) OR ((official_url IS NOT NULL) AND (checked_on IS NOT NULL)))),
    CONSTRAINT marketing_event_event_year_check CHECK (((event_year >= 2000) AND (event_year <= 2100))),
    CONSTRAINT marketing_event_evidence_status_check CHECK (((evidence_status)::text = ANY ((ARRAY['OFFICIAL_RANGE_PAST'::character varying, 'OFFICIAL_START_ONLY_END_UNVERIFIED'::character varying, 'RECURRING_RULE_NOT_OFFICIAL'::character varying, 'THIRD_PARTY_HOLIDAY_UNVERIFIED'::character varying, 'THIRD_PARTY_HOLIDAY_ESTIMATED'::character varying, 'ESTIMATED_NOT_CONFIRMED'::character varying, 'PRESS_DATES_MENTIONED_NOT_OFFICIAL'::character varying, 'SOURCE_UNVERIFIED'::character varying, 'NOT_ANNOUNCED'::character varying, 'NO_SOURCE_DATA'::character varying, 'NOT_PARTICIPATING_CLAIM'::character varying])::text[]))),
    CONSTRAINT marketing_event_occurrence_no_check CHECK ((occurrence_no >= 1))
);


--
-- Name: TABLE marketing_event; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.marketing_event IS '1,552건 중 1,546건이 이미 한 국가의 행사다. 국가와 플랫폼마다 날짜와 공식 확인 상태가 달라질 수 있어 한 행에 하나씩 둔다.';


--
-- Name: marketing_event_marketing_event_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.marketing_event ALTER COLUMN marketing_event_id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.marketing_event_marketing_event_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: note_folders; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.note_folders (
    folder_id integer NOT NULL,
    name character varying(60) NOT NULL,
    color character varying(20) NOT NULL,
    created_at timestamp with time zone NOT NULL,
    project_id uuid NOT NULL
);


--
-- Name: note_folders_folder_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.note_folders ALTER COLUMN folder_id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME public.note_folders_folder_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: paper; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.paper (
    paper_id character varying(15) NOT NULL,
    epmc_source character(3) NOT NULL,
    pmcid character varying(11),
    doi character varying(60),
    pub_year smallint NOT NULL,
    title text NOT NULL,
    authors text,
    license character varying(20),
    is_review boolean DEFAULT false NOT NULL,
    has_human_terms boolean DEFAULT false NOT NULL,
    has_animal_terms boolean DEFAULT false NOT NULL,
    has_cell_terms boolean DEFAULT false NOT NULL,
    abstract_sha256 character(64) NOT NULL,
    review_status character varying(9) DEFAULT 'auto'::character varying NOT NULL,
    source_file_id bigint NOT NULL,
    load_run_id bigint NOT NULL,
    CONSTRAINT paper_epmc_source_check CHECK ((epmc_source = ANY (ARRAY['MED'::bpchar, 'PPR'::bpchar, 'PMC'::bpchar, 'DOI'::bpchar]))),
    CONSTRAINT paper_pub_year_check CHECK (((pub_year >= 1900) AND (pub_year <= 2100))),
    CONSTRAINT paper_review_status_check CHECK (((review_status)::text = ANY ((ARRAY['auto'::character varying, 'approved'::character varying, 'retracted'::character varying])::text[])))
);


--
-- Name: TABLE paper; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.paper IS '논문 정보의 기준이다. 본문은 여기 두지 않고 paper_chunk 조각에 둔다.';


--
-- Name: paper_card; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.paper_card (
    card_no character varying(20) NOT NULL,
    paper_id character varying(15) NOT NULL,
    chunk_no smallint NOT NULL,
    ingredient_id character varying(13) NOT NULL,
    ingredient_name text NOT NULL,
    subject text NOT NULL,
    dose text NOT NULL,
    duration text NOT NULL,
    result text NOT NULL,
    direction character varying(6) NOT NULL,
    effects character varying(3)[] NOT NULL,
    reviewed_by character varying(50) NOT NULL,
    reviewed_on date NOT NULL,
    load_run_id bigint NOT NULL,
    CONSTRAINT paper_card_card_no_check CHECK (((card_no)::text ~ '^.+-[0-9]+$'::text)),
    CONSTRAINT paper_card_direction_check CHECK (((direction)::text = ANY ((ARRAY['좋아짐'::character varying, '일부 좋아짐'::character varying, '엇갈림'::character varying, '차이 없음'::character varying, '일부 나빠짐'::character varying, '나빠짐'::character varying])::text[]))),
    CONSTRAINT paper_card_dose_check CHECK ((dose <> ''::text)),
    CONSTRAINT paper_card_duration_check CHECK ((duration <> ''::text)),
    CONSTRAINT paper_card_effects_check CHECK (((cardinality(effects) > 0) AND (effects <@ ARRAY['항산화'::character varying(3), '주름'::character varying(3), '미백'::character varying(3), '보습'::character varying(3), '장벽'::character varying(3), '진정'::character varying(3), '피지'::character varying(3), '각질'::character varying(3), '자외선'::character varying(3)]))),
    CONSTRAINT paper_card_ingredient_name_check CHECK ((ingredient_name <> ''::text)),
    CONSTRAINT paper_card_result_check CHECK ((result <> ''::text)),
    CONSTRAINT paper_card_reviewed_by_check CHECK (((reviewed_by)::text = ANY ((ARRAY['사람'::character varying, 'AI'::character varying])::text[]))),
    CONSTRAINT paper_card_subject_check CHECK ((subject <> ''::text))
);


--
-- Name: TABLE paper_card; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.paper_card IS '논문 정리 카드. 원문과 맞춰 본 것만 넣는다. reviewed_by가 사람이면 사람이, AI면 AI만 맞춰 본 카드다.';


--
-- Name: paper_chunk; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.paper_chunk (
    paper_id character varying(15) NOT NULL,
    chunk_no smallint NOT NULL,
    label character varying(20) NOT NULL,
    section_title text,
    text_ko text NOT NULL,
    text_en text NOT NULL,
    embedding public.halfvec(512),
    embed_model character varying(60),
    source_sha256 character(64) NOT NULL,
    load_run_id bigint NOT NULL,
    translation_model character varying(60),
    is_abstract_only boolean,
    source_paragraphs smallint[],
    CONSTRAINT paper_chunk_check CHECK (((embedding IS NULL) = (embed_model IS NULL))),
    CONSTRAINT paper_chunk_chunk_no_check CHECK ((chunk_no >= 0)),
    CONSTRAINT paper_chunk_label_check CHECK (((label)::text = ANY ((ARRAY['abstract'::character varying, 'introduction'::character varying, 'methods'::character varying, 'results'::character varying, 'results_discussion'::character varying, 'discussion'::character varying, 'conclusion'::character varying, 'other'::character varying, 'table'::character varying, 'figure_caption'::character varying, 'reference'::character varying, 'author'::character varying, 'copyright'::character varying, 'keyword'::character varying, 'notice'::character varying])::text[])))
);


--
-- Name: TABLE paper_chunk; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.paper_chunk IS '논문 근거 검색용 조각. 원본 XML이 바뀌면 다시 만들고, 철회된 논문의 조각은 지운다. 검색에 쓰지 않는 조각은 벡터를 비운다.';


--
-- Name: paper_ingredient; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.paper_ingredient (
    paper_id character varying(15) NOT NULL,
    ingredient_id character varying(13) NOT NULL,
    is_ambiguous_name boolean DEFAULT false NOT NULL,
    load_run_id bigint NOT NULL
);


--
-- Name: TABLE paper_ingredient; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.paper_ingredient IS '논문과 성분은 N:M이다. 그 이름으로 검색됐다는 뜻이며 효능 근거가 아니다.';


--
-- Name: pipeline_run; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.pipeline_run (
    pipeline_run_id bigint NOT NULL,
    batch_id uuid NOT NULL,
    dataset_code character varying(50) NOT NULL,
    stage character varying(12) NOT NULL,
    attempt smallint DEFAULT 1 NOT NULL,
    run_reason character varying(12) DEFAULT 'scheduled'::character varying NOT NULL,
    parent_run_id bigint,
    status character varying(10) DEFAULT 'running'::character varying NOT NULL,
    started_at timestamp with time zone DEFAULT now() NOT NULL,
    finished_at timestamp with time zone,
    input_count integer,
    duplicate_count integer,
    excluded_count integer,
    held_count integer,
    clean_count integer,
    loaded_count integer,
    input_version character varying(64),
    output_version character varying(64),
    code_version character varying(40),
    log_uri text,
    error_summary text,
    CONSTRAINT pipeline_run_attempt_check CHECK ((attempt >= 1)),
    CONSTRAINT pipeline_run_check CHECK ((((status)::text <> ALL ((ARRAY['success'::character varying, 'failed'::character varying])::text[])) OR (finished_at IS NOT NULL))),
    CONSTRAINT pipeline_run_clean_count_check CHECK ((clean_count >= 0)),
    CONSTRAINT pipeline_run_duplicate_count_check CHECK ((duplicate_count >= 0)),
    CONSTRAINT pipeline_run_excluded_count_check CHECK ((excluded_count >= 0)),
    CONSTRAINT pipeline_run_held_count_check CHECK ((held_count >= 0)),
    CONSTRAINT pipeline_run_input_count_check CHECK ((input_count >= 0)),
    CONSTRAINT pipeline_run_loaded_count_check CHECK ((loaded_count >= 0)),
    CONSTRAINT pipeline_run_run_reason_check CHECK (((run_reason)::text = ANY ((ARRAY['scheduled'::character varying, 'manual'::character varying, 'retry'::character varying, 'correction'::character varying])::text[]))),
    CONSTRAINT pipeline_run_stage_check CHECK (((stage)::text = ANY ((ARRAY['collect'::character varying, 'preprocess'::character varying, 'load'::character varying, 'graph_sync'::character varying])::text[]))),
    CONSTRAINT pipeline_run_status_check CHECK (((status)::text = ANY ((ARRAY['running'::character varying, 'success'::character varying, 'failed'::character varying, 'skipped'::character varying])::text[])))
);


--
-- Name: TABLE pipeline_run; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.pipeline_run IS '네 단계의 기록 항목이 거의 같아 한 표로 관리한다. 단계는 stage로, 앞뒤 관계는 parent_run_id로 구분한다.';


--
-- Name: pipeline_run_pipeline_run_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.pipeline_run ALTER COLUMN pipeline_run_id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.pipeline_run_pipeline_run_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: product; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.product (
    product_id bigint NOT NULL,
    platform character varying(30) NOT NULL,
    external_product_id character varying(32) NOT NULL,
    country_code character(2) NOT NULL,
    product_type_code character varying(20) NOT NULL,
    type_status character varying(15) DEFAULT 'auto'::character varying NOT NULL,
    title text NOT NULL,
    shop_external_id character varying(32),
    shop_name character varying(200),
    platform_category character varying(100),
    launch_date date,
    volume_value numeric(8,2),
    volume_unit character varying(2),
    source_file_id bigint NOT NULL,
    source_locator character varying(120) NOT NULL,
    load_run_id bigint NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT product_check CHECK (((volume_value IS NULL) = (volume_unit IS NULL))),
    CONSTRAINT product_type_status_check CHECK (((type_status)::text = ANY ((ARRAY['auto'::character varying, 'human_verified'::character varying])::text[]))),
    CONSTRAINT product_volume_unit_check CHECK (((volume_unit)::text = ANY ((ARRAY['ml'::character varying, 'g'::character varying])::text[]))),
    CONSTRAINT product_volume_value_check CHECK ((volume_value > (0)::numeric))
);


--
-- Name: TABLE product; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.product IS '상품명과 유형은 거의 그대로지만 판매량은 달마다 바뀐다. 리뷰는 있는데 월별 지표가 없는 상품도 11개라 지표 표 하나로는 리뷰를 연결할 수 없다.';


--
-- Name: product_monthly; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.product_monthly (
    product_monthly_id bigint NOT NULL,
    product_id bigint NOT NULL,
    observed_month date NOT NULL,
    month_basis character varying(20) NOT NULL,
    currency character(3) NOT NULL,
    price_low numeric(14,2),
    price_high numeric(14,2),
    price_variant_count smallint,
    units_sold integer NOT NULL,
    gmv_native numeric(18,2),
    gmv_status character varying(10) DEFAULT 'estimated'::character varying NOT NULL,
    collected_at timestamp with time zone,
    source_file_id bigint NOT NULL,
    source_locator character varying(120) NOT NULL,
    load_run_id bigint NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT product_monthly_check CHECK ((price_low <= price_high)),
    CONSTRAINT product_monthly_check1 CHECK ((num_nonnulls(price_low, price_high, price_variant_count) = ANY (ARRAY[0, 3]))),
    CONSTRAINT product_monthly_currency_check CHECK ((currency ~ '^[A-Z]{3}$'::text)),
    CONSTRAINT product_monthly_gmv_native_check CHECK ((gmv_native >= (0)::numeric)),
    CONSTRAINT product_monthly_gmv_status_check CHECK (((gmv_status)::text = ANY ((ARRAY['estimated'::character varying, 'confirmed'::character varying])::text[]))),
    CONSTRAINT product_monthly_month_basis_check CHECK (((month_basis)::text = ANY ((ARRAY['labelled'::character varying, 'same_sales'::character varying])::text[]))),
    CONSTRAINT product_monthly_observed_month_check CHECK ((EXTRACT(day FROM observed_month) = (1)::numeric)),
    CONSTRAINT product_monthly_price_high_check CHECK ((price_high >= (0)::numeric)),
    CONSTRAINT product_monthly_price_low_check CHECK ((price_low >= (0)::numeric)),
    CONSTRAINT product_monthly_price_variant_count_check CHECK ((price_variant_count >= 1)),
    CONSTRAINT product_monthly_units_sold_check CHECK ((units_sold >= 0))
);


--
-- Name: TABLE product_monthly; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.product_monthly IS '판매량은 달마다 새 값이 생긴다. 상품 표에 두면 지난달 값이 사라진다. 가격은 가장 최근 달만 넣는다. 지난달을 조회해도 가격은 조회한 날 값이 오기 때문이다.';


--
-- Name: product_monthly_product_monthly_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.product_monthly ALTER COLUMN product_monthly_id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.product_monthly_product_monthly_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: product_product_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.product ALTER COLUMN product_id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.product_product_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: product_review; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.product_review (
    product_review_id bigint NOT NULL,
    review_key character(24) NOT NULL,
    product_id bigint NOT NULL,
    rating smallint NOT NULL,
    review_date date NOT NULL,
    collected_at timestamp with time zone,
    language_candidate character varying(10),
    text_length integer NOT NULL,
    is_low_rating_sample boolean DEFAULT false NOT NULL,
    source_file_id bigint NOT NULL,
    source_locator character varying(120) NOT NULL,
    load_run_id bigint NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT product_review_rating_check CHECK (((rating >= 1) AND (rating <= 5))),
    CONSTRAINT product_review_text_length_check CHECK ((text_length >= 0))
);


--
-- Name: TABLE product_review; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.product_review IS '상품 하나에 리뷰가 여러 개다. 국가와 제품 유형은 상품에서 알 수 있어 반복하지 않는다.';


--
-- Name: product_review_product_review_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.product_review ALTER COLUMN product_review_id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.product_review_product_review_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: product_type; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.product_type (
    product_type_code character varying(20) NOT NULL,
    name_ko character varying(20) NOT NULL,
    CONSTRAINT product_type_product_type_code_check CHECK (((product_type_code)::text ~ '^[a-z]+$'::text))
);


--
-- Name: TABLE product_type; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.product_type IS '상품과 목업이 참조하고 소희 담당 데이터도 같은 코드를 쓸 예정이다. CHECK로 표마다 적으면 유형을 바꿀 때 양쪽 담당자의 표를 모두 고쳐야 한다.';


--
-- Name: project_versions; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.project_versions (
    id bigint NOT NULL,
    version smallint NOT NULL,
    target_country character varying(2) NOT NULL,
    target_qty integer,
    budget_10k_krw integer,
    volume_ml integer,
    launch_date date,
    extra_requirements text NOT NULL,
    analysis jsonb,
    created_at timestamp with time zone NOT NULL,
    project_id uuid NOT NULL,
    CONSTRAINT project_versions_budget_10k_krw_check CHECK ((budget_10k_krw >= 0)),
    CONSTRAINT project_versions_target_qty_check CHECK ((target_qty >= 0)),
    CONSTRAINT project_versions_version_check CHECK ((version >= 0)),
    CONSTRAINT project_versions_volume_ml_check CHECK ((volume_ml >= 0))
);


--
-- Name: project_versions_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.project_versions ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME public.project_versions_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: projects; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.projects (
    project_id uuid NOT NULL,
    title character varying(100) NOT NULL,
    target_country character varying(2) NOT NULL,
    product_type character varying(20) NOT NULL,
    skin_concerns jsonb NOT NULL,
    target_effects jsonb NOT NULL,
    bench_ph numeric(4,2),
    current_version smallint NOT NULL,
    last_step character varying(30) NOT NULL,
    created_at timestamp with time zone NOT NULL,
    final_note_id uuid,
    user_id uuid NOT NULL,
    CONSTRAINT projects_current_version_check CHECK ((current_version >= 0))
);


--
-- Name: reference_product; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.reference_product (
    barcode character varying(14) NOT NULL,
    name character varying(200),
    brand character varying(200),
    product_type_codes character varying(20)[] NOT NULL,
    country_codes character(2)[] NOT NULL,
    source_modified_on date,
    source_file_id bigint NOT NULL,
    load_run_id bigint NOT NULL,
    CONSTRAINT reference_product_product_type_codes_check CHECK ((product_type_codes <@ ARRAY['serum'::character varying(20), 'toner'::character varying(20), 'cream'::character varying(20)]))
);


--
-- Name: TABLE reference_product; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.reference_product IS 'FastMoss 상품과 공통 식별자가 없어 합칠 수 없다. 전성분 참고 자료로만 쓴다.';


--
-- Name: reference_product_ingredient; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.reference_product_ingredient (
    barcode character varying(14) NOT NULL,
    "position" smallint NOT NULL,
    raw_name text NOT NULL,
    ingredient_id character varying(13),
    match_method character varying(15) NOT NULL,
    CONSTRAINT reference_product_ingredient_match_method_check CHECK (((match_method)::text = ANY ((ARRAY['exact_name'::character varying, 'exact_alias'::character varying, 'cleaned_name'::character varying, 'cleaned_alias'::character varying, 'part_name'::character varying, 'part_alias'::character varying, 'unmatched'::character varying])::text[]))),
    CONSTRAINT reference_product_ingredient_position_check CHECK (("position" >= 1))
);


--
-- Name: TABLE reference_product_ingredient; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.reference_product_ingredient IS '제품 하나에 성분이 여러 개고, 성분으로 제품을 거꾸로 찾아야 한다. 연결하지 못한 표기도 원문으로 남긴다.';


--
-- Name: saved_documents; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.saved_documents (
    saved_id uuid NOT NULL,
    saved_key uuid NOT NULL,
    title character varying(100) NOT NULL,
    version smallint NOT NULL,
    status character varying(10) NOT NULL,
    condition_version smallint NOT NULL,
    created_at timestamp with time zone NOT NULL,
    marketing_doc_id integer,
    product_doc_id integer,
    project_id uuid NOT NULL,
    CONSTRAINT saved_documents_condition_version_check CHECK ((condition_version >= 0)),
    CONSTRAINT saved_documents_version_check CHECK ((version >= 0))
);


--
-- Name: search_interest; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.search_interest (
    search_interest_id bigint NOT NULL,
    request_key character varying(30) NOT NULL,
    country_code character(2) NOT NULL,
    keyword character varying(40) NOT NULL,
    keyword_lang character varying(5) NOT NULL,
    keyword_kind character varying(8) NOT NULL,
    product_type_code character varying(20),
    period_start date NOT NULL,
    period_end date NOT NULL,
    value smallint NOT NULL,
    source_file_id bigint NOT NULL,
    load_run_id bigint NOT NULL,
    CONSTRAINT search_interest_check CHECK ((period_end >= period_start)),
    CONSTRAINT search_interest_check1 CHECK ((((keyword_kind)::text <> 'concern'::text) OR (product_type_code IS NULL))),
    CONSTRAINT search_interest_keyword_kind_check CHECK (((keyword_kind)::text = ANY ((ARRAY['product'::character varying, 'concern'::character varying])::text[]))),
    CONSTRAINT search_interest_keyword_lang_check CHECK (((keyword_lang)::text = ANY ((ARRAY['en'::character varying, 'local'::character varying])::text[]))),
    CONSTRAINT search_interest_value_check CHECK (((value >= 0) AND (value <= 100)))
);


--
-- Name: TABLE search_interest; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.search_interest IS '주별 추이와 국가별 비교는 컬럼이 같고, 둘 다 같은 요청 안에서만 비교할 수 있다. 수집기와 갱신 책임도 같아 한 표에 둔다.';


--
-- Name: search_interest_search_interest_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.search_interest ALTER COLUMN search_interest_id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.search_interest_search_interest_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: source_file; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.source_file (
    source_file_id bigint NOT NULL,
    data_source_id bigint NOT NULL,
    collect_run_id bigint,
    source_key character varying(120) NOT NULL,
    sha256 character(64),
    storage_uri text NOT NULL,
    request_params jsonb,
    collected_at timestamp with time zone
);


--
-- Name: TABLE source_file; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.source_file IS '수치 하나가 어느 원본에서 왔는지 되짚고, 같은 파일을 두 번 적재하지 않게 막는다.';


--
-- Name: source_file_source_file_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.source_file ALTER COLUMN source_file_id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.source_file_source_file_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: trade_monthly; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.trade_monthly (
    trade_monthly_id bigint NOT NULL,
    reporter_country_code character(2) NOT NULL,
    partner_country_code character(2) NOT NULL,
    hs_code character(10) NOT NULL,
    trade_month date NOT NULL,
    export_usd numeric(18,0) NOT NULL,
    export_kg numeric(18,3) NOT NULL,
    import_usd numeric(18,0) NOT NULL,
    import_kg numeric(18,3) NOT NULL,
    source_unit character varying(20) NOT NULL,
    is_provisional boolean,
    source_file_id bigint NOT NULL,
    source_locator character varying(120) NOT NULL,
    load_run_id bigint NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT trade_monthly_check CHECK ((reporter_country_code <> partner_country_code)),
    CONSTRAINT trade_monthly_export_kg_check CHECK ((export_kg >= (0)::numeric)),
    CONSTRAINT trade_monthly_export_usd_check CHECK ((export_usd >= (0)::numeric)),
    CONSTRAINT trade_monthly_hs_code_check CHECK ((hs_code ~ '^[0-9]{10}$'::text)),
    CONSTRAINT trade_monthly_import_kg_check CHECK ((import_kg >= (0)::numeric)),
    CONSTRAINT trade_monthly_import_usd_check CHECK ((import_usd >= (0)::numeric)),
    CONSTRAINT trade_monthly_source_unit_check CHECK (((source_unit)::text = ANY ((ARRAY['thousand_usd_tonne'::character varying, 'usd_kg'::character varying])::text[]))),
    CONSTRAINT trade_monthly_trade_month_check CHECK ((EXTRACT(day FROM trade_month) = (1)::numeric))
);


--
-- Name: TABLE trade_monthly; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.trade_monthly IS '국가와 월마다 관측되는 통계다. 금액과 중량, 수출과 수입은 같은 원본 행의 값이라 한 표에 둔다.';


--
-- Name: trade_monthly_trade_monthly_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.trade_monthly ALTER COLUMN trade_monthly_id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.trade_monthly_trade_monthly_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: users; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.users (
    password character varying(128) NOT NULL,
    last_login timestamp with time zone,
    is_superuser boolean NOT NULL,
    is_staff boolean NOT NULL,
    is_active boolean NOT NULL,
    date_joined timestamp with time zone NOT NULL,
    id uuid NOT NULL,
    email character varying(150) NOT NULL,
    name character varying(50) NOT NULL,
    brand character varying(80) NOT NULL,
    export_country character varying(2) NOT NULL,
    stage character varying(20) NOT NULL
);


--
-- Name: users_groups; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.users_groups (
    id bigint NOT NULL,
    user_id uuid NOT NULL,
    group_id integer NOT NULL
);


--
-- Name: users_groups_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.users_groups ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME public.users_groups_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: users_user_permissions; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.users_user_permissions (
    id bigint NOT NULL,
    user_id uuid NOT NULL,
    permission_id integer NOT NULL
);


--
-- Name: users_user_permissions_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.users_user_permissions ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME public.users_user_permissions_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: v_export_summary; Type: VIEW; Schema: public; Owner: -
--

CREATE VIEW public.v_export_summary AS
 WITH m AS (
         SELECT max(trade_monthly.trade_month) AS last_month
           FROM public.trade_monthly
          WHERE (trade_monthly.reporter_country_code = 'KR'::bpchar)
        ), s AS (
         SELECT t.partner_country_code AS country_code,
            t.hs_code,
            m.last_month,
            sum(t.export_usd) FILTER (WHERE (t.trade_month > (m.last_month - '6 mons'::interval))) AS export_6m_usd,
            sum(t.export_usd) FILTER (WHERE (t.trade_month > (m.last_month - '3 mons'::interval))) AS export_3m_usd,
            sum(t.export_usd) FILTER (WHERE ((t.trade_month > (m.last_month - '1 year 3 mons'::interval)) AND (t.trade_month <= (m.last_month - '1 year'::interval)))) AS export_3m_prev_usd
           FROM (public.trade_monthly t
             CROSS JOIN m)
          WHERE (t.reporter_country_code = 'KR'::bpchar)
          GROUP BY t.partner_country_code, t.hs_code, m.last_month
        )
 SELECT country_code,
    hs_code,
    last_month,
    export_6m_usd,
    rank() OVER (PARTITION BY hs_code ORDER BY export_6m_usd DESC) AS rank_6m,
    (((export_3m_usd / NULLIF(export_3m_prev_usd, (0)::numeric)) - (1)::numeric) * (100)::numeric) AS yoy_3m_pct
   FROM s;


--
-- Name: v_manufacturer_candidate; Type: VIEW; Schema: public; Owner: -
--

CREATE VIEW public.v_manufacturer_candidate AS
 SELECT o.manufacturer_id,
    m.company_name,
    o.listed_company_name,
    o.moq_min,
    o.moq_condition,
    o.product_type_codes,
    o.supported_forms_text,
    o.contact_url,
    o.checked_on,
    (EXISTS ( SELECT 1
           FROM public.manufacturer_certification c
          WHERE ((c.manufacturer_id = o.manufacturer_id) AND ((c.cert_type)::text = 'CGMP'::text)))) AS is_cgmp_listed
   FROM (( SELECT DISTINCT ON (manufacturer_offer.listed_company_name) manufacturer_offer.manufacturer_offer_id,
            manufacturer_offer.manufacturer_id,
            manufacturer_offer.listed_company_name,
            manufacturer_offer.business_number,
            manufacturer_offer.business_number_basis,
            manufacturer_offer.review_decision,
            manufacturer_offer.decision_reason,
            manufacturer_offer.company_role,
            manufacturer_offer.moq_min,
            manufacturer_offer.moq_condition,
            manufacturer_offer.product_type_codes,
            manufacturer_offer.supported_forms_text,
            manufacturer_offer.contact_url,
            manufacturer_offer.evidence_url,
            manufacturer_offer.review_note,
            manufacturer_offer.checked_on,
            manufacturer_offer.is_company_confirmed,
            manufacturer_offer.source_file_id,
            manufacturer_offer.source_locator,
            manufacturer_offer.load_run_id,
            manufacturer_offer.updated_at
           FROM public.manufacturer_offer
          WHERE (manufacturer_offer.review_decision IS NOT NULL)
          ORDER BY manufacturer_offer.listed_company_name, manufacturer_offer.checked_on DESC) o
     JOIN public.manufacturer m USING (manufacturer_id))
  WHERE (((o.review_decision)::text = 'keep'::text) AND (EXISTS ( SELECT 1
           FROM public.manufacturer_site s
          WHERE (s.manufacturer_id = o.manufacturer_id))));


--
-- Name: v_price_band; Type: VIEW; Schema: public; Owner: -
--

CREATE VIEW public.v_price_band AS
 SELECT p.country_code,
    p.product_type_code,
    m.currency,
    m.observed_month,
    p.volume_value,
    p.volume_unit,
    count(*) AS sample_count,
    percentile_cont((0.25)::double precision) WITHIN GROUP (ORDER BY ((m.price_low)::double precision)) AS p25,
    percentile_cont((0.5)::double precision) WITHIN GROUP (ORDER BY ((m.price_low)::double precision)) AS median,
    percentile_cont((0.75)::double precision) WITHIN GROUP (ORDER BY ((m.price_low)::double precision)) AS p75
   FROM (public.product_monthly m
     JOIN public.product p USING (product_id))
  WHERE (m.price_low = m.price_high)
  GROUP BY p.country_code, p.product_type_code, m.currency, m.observed_month, p.volume_value, p.volume_unit;


--
-- Name: v_product_sales_share; Type: VIEW; Schema: public; Owner: -
--

CREATE VIEW public.v_product_sales_share AS
 SELECT p.country_code,
    m.observed_month,
    p.product_type_code,
    sum(m.units_sold) AS units_sold,
    ((sum(m.units_sold))::numeric / NULLIF(sum(sum(m.units_sold)) OVER (PARTITION BY p.country_code, m.observed_month), (0)::numeric)) AS share
   FROM (public.product_monthly m
     JOIN public.product p USING (product_id))
  GROUP BY p.country_code, m.observed_month, p.product_type_code;


--
-- Name: v_regulation_by_country; Type: VIEW; Schema: public; Owner: -
--

CREATE VIEW public.v_regulation_by_country AS
 SELECT c.country_code,
    r.ingredient_id,
    r.jurisdiction_code,
    r.list_type,
    r.needs_verification,
    r.max_concentration,
    r.product_scope,
    r.conditions,
    r.reference,
    r.source_as_of,
    r.ingredient_regulation_id
   FROM (public.country c
     JOIN public.ingredient_regulation r ON ((((r.jurisdiction_code)::bpchar = c.country_code) OR ((r.jurisdiction_code)::text = (c.bloc_code)::text))))
  WHERE (c.is_sales_market AND r.is_current);


--
-- Name: v_review_rating; Type: VIEW; Schema: public; Owner: -
--

CREATE VIEW public.v_review_rating AS
 SELECT p.country_code,
    p.product_type_code,
    r.rating,
    count(*) AS review_count
   FROM (public.product_review r
     JOIN public.product p USING (product_id))
  WHERE (NOT r.is_low_rating_sample)
  GROUP BY p.country_code, p.product_type_code, r.rating;


--
-- Name: radar_scenario radar_scenario_country_code_product_type_code_scenario_code_key; Type: CONSTRAINT; Schema: mock; Owner: -
--

ALTER TABLE ONLY mock.radar_scenario
    ADD CONSTRAINT radar_scenario_country_code_product_type_code_scenario_code_key UNIQUE (country_code, product_type_code, scenario_code);


--
-- Name: radar_scenario radar_scenario_pkey; Type: CONSTRAINT; Schema: mock; Owner: -
--

ALTER TABLE ONLY mock.radar_scenario
    ADD CONSTRAINT radar_scenario_pkey PRIMARY KEY (radar_scenario_id);


--
-- Name: radar_week radar_week_pkey; Type: CONSTRAINT; Schema: mock; Owner: -
--

ALTER TABLE ONLY mock.radar_week
    ADD CONSTRAINT radar_week_pkey PRIMARY KEY (radar_scenario_id, week_no);


--
-- Name: ad_expression_rule ad_expression_rule_jurisdiction_code_quote_original_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ad_expression_rule
    ADD CONSTRAINT ad_expression_rule_jurisdiction_code_quote_original_key UNIQUE (jurisdiction_code, quote_original);


--
-- Name: ad_expression_rule ad_expression_rule_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ad_expression_rule
    ADD CONSTRAINT ad_expression_rule_pkey PRIMARY KEY (ad_expression_rule_id);


--
-- Name: ai_runs ai_runs_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ai_runs
    ADD CONSTRAINT ai_runs_pkey PRIMARY KEY (run_id);


--
-- Name: ai_usage ai_usage_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ai_usage
    ADD CONSTRAINT ai_usage_pkey PRIMARY KEY (id);


--
-- Name: ai_usage ai_usage_uq; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ai_usage
    ADD CONSTRAINT ai_usage_uq UNIQUE (user_id, day);


--
-- Name: auth_group auth_group_name_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.auth_group
    ADD CONSTRAINT auth_group_name_key UNIQUE (name);


--
-- Name: auth_group_permissions auth_group_permissions_group_id_permission_id_0cd325b0_uniq; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.auth_group_permissions
    ADD CONSTRAINT auth_group_permissions_group_id_permission_id_0cd325b0_uniq UNIQUE (group_id, permission_id);


--
-- Name: auth_group_permissions auth_group_permissions_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.auth_group_permissions
    ADD CONSTRAINT auth_group_permissions_pkey PRIMARY KEY (id);


--
-- Name: auth_group auth_group_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.auth_group
    ADD CONSTRAINT auth_group_pkey PRIMARY KEY (id);


--
-- Name: auth_permission auth_permission_content_type_id_codename_01ab375a_uniq; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.auth_permission
    ADD CONSTRAINT auth_permission_content_type_id_codename_01ab375a_uniq UNIQUE (content_type_id, codename);


--
-- Name: auth_permission auth_permission_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.auth_permission
    ADD CONSTRAINT auth_permission_pkey PRIMARY KEY (id);


--
-- Name: bench_items bench_items_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.bench_items
    ADD CONSTRAINT bench_items_pkey PRIMARY KEY (id);


--
-- Name: bench_items bench_items_uq; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.bench_items
    ADD CONSTRAINT bench_items_uq UNIQUE (project_id, ingredient_id);


--
-- Name: chat_messages chat_messages_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.chat_messages
    ADD CONSTRAINT chat_messages_pkey PRIMARY KEY (message_id);


--
-- Name: country country_iso3_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.country
    ADD CONSTRAINT country_iso3_key UNIQUE (iso3);


--
-- Name: country country_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.country
    ADD CONSTRAINT country_pkey PRIMARY KEY (country_code);


--
-- Name: data_source data_source_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.data_source
    ADD CONSTRAINT data_source_pkey PRIMARY KEY (data_source_id);


--
-- Name: data_source data_source_source_code_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.data_source
    ADD CONSTRAINT data_source_source_code_key UNIQUE (source_code);


--
-- Name: django_admin_log django_admin_log_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.django_admin_log
    ADD CONSTRAINT django_admin_log_pkey PRIMARY KEY (id);


--
-- Name: django_content_type django_content_type_app_label_model_76bd3d3b_uniq; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.django_content_type
    ADD CONSTRAINT django_content_type_app_label_model_76bd3d3b_uniq UNIQUE (app_label, model);


--
-- Name: django_content_type django_content_type_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.django_content_type
    ADD CONSTRAINT django_content_type_pkey PRIMARY KEY (id);


--
-- Name: django_migrations django_migrations_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.django_migrations
    ADD CONSTRAINT django_migrations_pkey PRIMARY KEY (id);


--
-- Name: django_session django_session_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.django_session
    ADD CONSTRAINT django_session_pkey PRIMARY KEY (session_key);


--
-- Name: documents documents_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.documents
    ADD CONSTRAINT documents_pkey PRIMARY KEY (document_id);


--
-- Name: documents documents_version_uq; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.documents
    ADD CONSTRAINT documents_version_uq UNIQUE (doc_key, version);


--
-- Name: ingredient_alias ingredient_alias_ingredient_id_alias_key_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ingredient_alias
    ADD CONSTRAINT ingredient_alias_ingredient_id_alias_key_key UNIQUE (ingredient_id, alias_key);


--
-- Name: ingredient_alias ingredient_alias_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ingredient_alias
    ADD CONSTRAINT ingredient_alias_pkey PRIMARY KEY (ingredient_alias_id);


--
-- Name: ingredient_merge ingredient_merge_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ingredient_merge
    ADD CONSTRAINT ingredient_merge_pkey PRIMARY KEY (old_ingredient_id);


--
-- Name: ingredient_pair_evidence ingredient_pair_evidence_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ingredient_pair_evidence
    ADD CONSTRAINT ingredient_pair_evidence_pkey PRIMARY KEY (evidence_id);


--
-- Name: ingredient ingredient_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ingredient
    ADD CONSTRAINT ingredient_pkey PRIMARY KEY (ingredient_id);


--
-- Name: ingredient_regulation ingredient_regulation_content_key_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ingredient_regulation
    ADD CONSTRAINT ingredient_regulation_content_key_key UNIQUE (content_key);


--
-- Name: ingredient_regulation ingredient_regulation_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ingredient_regulation
    ADD CONSTRAINT ingredient_regulation_pkey PRIMARY KEY (ingredient_regulation_id);


--
-- Name: jurisdiction jurisdiction_name_ko_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.jurisdiction
    ADD CONSTRAINT jurisdiction_name_ko_key UNIQUE (name_ko);


--
-- Name: jurisdiction jurisdiction_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.jurisdiction
    ADD CONSTRAINT jurisdiction_pkey PRIMARY KEY (jurisdiction_code);


--
-- Name: lab_ab_tests lab_ab_tests_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.lab_ab_tests
    ADD CONSTRAINT lab_ab_tests_pkey PRIMARY KEY (ab_id);


--
-- Name: lab_notes lab_notes_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.lab_notes
    ADD CONSTRAINT lab_notes_pkey PRIMARY KEY (note_id);


--
-- Name: lab_notes lab_notes_version_uq; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.lab_notes
    ADD CONSTRAINT lab_notes_version_uq UNIQUE (experiment_id, experiment_version);


--
-- Name: manufacturer manufacturer_business_number_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.manufacturer
    ADD CONSTRAINT manufacturer_business_number_key UNIQUE (business_number);


--
-- Name: manufacturer_certification manufacturer_certification_cert_type_business_number_addres_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.manufacturer_certification
    ADD CONSTRAINT manufacturer_certification_cert_type_business_number_addres_key UNIQUE NULLS NOT DISTINCT (cert_type, business_number, address_sigungu);


--
-- Name: manufacturer_certification manufacturer_certification_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.manufacturer_certification
    ADD CONSTRAINT manufacturer_certification_pkey PRIMARY KEY (certification_id);


--
-- Name: manufacturer_matches manufacturer_matches_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.manufacturer_matches
    ADD CONSTRAINT manufacturer_matches_pkey PRIMARY KEY (match_id);


--
-- Name: manufacturer_offer manufacturer_offer_listed_company_name_checked_on_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.manufacturer_offer
    ADD CONSTRAINT manufacturer_offer_listed_company_name_checked_on_key UNIQUE (listed_company_name, checked_on);


--
-- Name: manufacturer_offer manufacturer_offer_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.manufacturer_offer
    ADD CONSTRAINT manufacturer_offer_pkey PRIMARY KEY (manufacturer_offer_id);


--
-- Name: manufacturer manufacturer_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.manufacturer
    ADD CONSTRAINT manufacturer_pkey PRIMARY KEY (manufacturer_id);


--
-- Name: manufacturer_site manufacturer_site_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.manufacturer_site
    ADD CONSTRAINT manufacturer_site_pkey PRIMARY KEY (manufacturer_site_id);


--
-- Name: manufacturer_site manufacturer_site_registration_no_address_sigungu_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.manufacturer_site
    ADD CONSTRAINT manufacturer_site_registration_no_address_sigungu_key UNIQUE NULLS NOT DISTINCT (registration_no, address_sigungu);


--
-- Name: market_indicators market_indicators_forecast_run_id_country_code_horizon_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.market_indicators
    ADD CONSTRAINT market_indicators_forecast_run_id_country_code_horizon_key UNIQUE (forecast_run_id, country_code, horizon);


--
-- Name: market_indicators market_indicators_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.market_indicators
    ADD CONSTRAINT market_indicators_pkey PRIMARY KEY (indicator_id);


--
-- Name: market_size_yearly market_size_yearly_data_source_id_country_code_stat_year_ca_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.market_size_yearly
    ADD CONSTRAINT market_size_yearly_data_source_id_country_code_stat_year_ca_key UNIQUE (data_source_id, country_code, stat_year, category_label);


--
-- Name: market_size_yearly market_size_yearly_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.market_size_yearly
    ADD CONSTRAINT market_size_yearly_pkey PRIMARY KEY (market_size_id);


--
-- Name: marketing_event marketing_event_event_key_country_code_platform_event_year__key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.marketing_event
    ADD CONSTRAINT marketing_event_event_key_country_code_platform_event_year__key UNIQUE (event_key, country_code, platform, event_year, occurrence_no);


--
-- Name: marketing_event marketing_event_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.marketing_event
    ADD CONSTRAINT marketing_event_pkey PRIMARY KEY (marketing_event_id);


--
-- Name: note_folders note_folders_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.note_folders
    ADD CONSTRAINT note_folders_pkey PRIMARY KEY (folder_id);


--
-- Name: paper_card paper_card_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.paper_card
    ADD CONSTRAINT paper_card_pkey PRIMARY KEY (card_no);


--
-- Name: paper_chunk paper_chunk_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.paper_chunk
    ADD CONSTRAINT paper_chunk_pkey PRIMARY KEY (paper_id, chunk_no);


--
-- Name: paper paper_doi_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.paper
    ADD CONSTRAINT paper_doi_key UNIQUE (doi);


--
-- Name: paper_ingredient paper_ingredient_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.paper_ingredient
    ADD CONSTRAINT paper_ingredient_pkey PRIMARY KEY (paper_id, ingredient_id);


--
-- Name: paper paper_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.paper
    ADD CONSTRAINT paper_pkey PRIMARY KEY (paper_id);


--
-- Name: pipeline_run pipeline_run_batch_id_dataset_code_stage_attempt_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.pipeline_run
    ADD CONSTRAINT pipeline_run_batch_id_dataset_code_stage_attempt_key UNIQUE (batch_id, dataset_code, stage, attempt);


--
-- Name: pipeline_run pipeline_run_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.pipeline_run
    ADD CONSTRAINT pipeline_run_pkey PRIMARY KEY (pipeline_run_id);


--
-- Name: product_monthly product_monthly_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.product_monthly
    ADD CONSTRAINT product_monthly_pkey PRIMARY KEY (product_monthly_id);


--
-- Name: product_monthly product_monthly_product_id_observed_month_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.product_monthly
    ADD CONSTRAINT product_monthly_product_id_observed_month_key UNIQUE (product_id, observed_month);


--
-- Name: product product_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.product
    ADD CONSTRAINT product_pkey PRIMARY KEY (product_id);


--
-- Name: product product_platform_external_product_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.product
    ADD CONSTRAINT product_platform_external_product_id_key UNIQUE (platform, external_product_id);


--
-- Name: product_review product_review_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.product_review
    ADD CONSTRAINT product_review_pkey PRIMARY KEY (product_review_id);


--
-- Name: product_review product_review_review_key_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.product_review
    ADD CONSTRAINT product_review_review_key_key UNIQUE (review_key);


--
-- Name: product_type product_type_name_ko_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.product_type
    ADD CONSTRAINT product_type_name_ko_key UNIQUE (name_ko);


--
-- Name: product_type product_type_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.product_type
    ADD CONSTRAINT product_type_pkey PRIMARY KEY (product_type_code);


--
-- Name: project_versions project_versions_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.project_versions
    ADD CONSTRAINT project_versions_pkey PRIMARY KEY (id);


--
-- Name: project_versions project_versions_uq; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.project_versions
    ADD CONSTRAINT project_versions_uq UNIQUE (project_id, version);


--
-- Name: projects projects_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.projects
    ADD CONSTRAINT projects_pkey PRIMARY KEY (project_id);


--
-- Name: reference_product_ingredient reference_product_ingredient_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.reference_product_ingredient
    ADD CONSTRAINT reference_product_ingredient_pkey PRIMARY KEY (barcode, "position");


--
-- Name: reference_product reference_product_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.reference_product
    ADD CONSTRAINT reference_product_pkey PRIMARY KEY (barcode);


--
-- Name: saved_documents saved_documents_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.saved_documents
    ADD CONSTRAINT saved_documents_pkey PRIMARY KEY (saved_id);


--
-- Name: saved_documents saved_documents_uq; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.saved_documents
    ADD CONSTRAINT saved_documents_uq UNIQUE (saved_key, version);


--
-- Name: search_interest search_interest_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.search_interest
    ADD CONSTRAINT search_interest_pkey PRIMARY KEY (search_interest_id);


--
-- Name: search_interest search_interest_request_key_country_code_keyword_period_sta_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.search_interest
    ADD CONSTRAINT search_interest_request_key_country_code_keyword_period_sta_key UNIQUE (request_key, country_code, keyword, period_start);


--
-- Name: source_file source_file_data_source_id_sha256_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.source_file
    ADD CONSTRAINT source_file_data_source_id_sha256_key UNIQUE (data_source_id, sha256);


--
-- Name: source_file source_file_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.source_file
    ADD CONSTRAINT source_file_pkey PRIMARY KEY (source_file_id);


--
-- Name: source_file source_file_source_key_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.source_file
    ADD CONSTRAINT source_file_source_key_key UNIQUE (source_key);


--
-- Name: trade_monthly trade_monthly_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.trade_monthly
    ADD CONSTRAINT trade_monthly_pkey PRIMARY KEY (trade_monthly_id);


--
-- Name: trade_monthly trade_monthly_reporter_country_code_partner_country_code_hs_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.trade_monthly
    ADD CONSTRAINT trade_monthly_reporter_country_code_partner_country_code_hs_key UNIQUE (reporter_country_code, partner_country_code, hs_code, trade_month);


--
-- Name: ai_runs unique_run_request; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ai_runs
    ADD CONSTRAINT unique_run_request UNIQUE (project_id, request_id);


--
-- Name: users users_email_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.users
    ADD CONSTRAINT users_email_key UNIQUE (email);


--
-- Name: users_groups users_groups_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.users_groups
    ADD CONSTRAINT users_groups_pkey PRIMARY KEY (id);


--
-- Name: users_groups users_groups_user_id_group_id_fc7788e8_uniq; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.users_groups
    ADD CONSTRAINT users_groups_user_id_group_id_fc7788e8_uniq UNIQUE (user_id, group_id);


--
-- Name: users users_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.users
    ADD CONSTRAINT users_pkey PRIMARY KEY (id);


--
-- Name: users_user_permissions users_user_permissions_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.users_user_permissions
    ADD CONSTRAINT users_user_permissions_pkey PRIMARY KEY (id);


--
-- Name: users_user_permissions users_user_permissions_user_id_permission_id_3b86cbdf_uniq; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.users_user_permissions
    ADD CONSTRAINT users_user_permissions_user_id_permission_id_3b86cbdf_uniq UNIQUE (user_id, permission_id);


--
-- Name: ai_runs_parent_run_id_b93984ec; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ai_runs_parent_run_id_b93984ec ON public.ai_runs USING btree (parent_run_id);


--
-- Name: ai_runs_project_id_51153d29; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ai_runs_project_id_51153d29 ON public.ai_runs USING btree (project_id);


--
-- Name: ai_runs_user_id_b1bc2195; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ai_runs_user_id_b1bc2195 ON public.ai_runs USING btree (user_id);


--
-- Name: ai_usage_user_id_f0e331fd; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ai_usage_user_id_f0e331fd ON public.ai_usage USING btree (user_id);


--
-- Name: auth_group_name_a6ea08ec_like; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX auth_group_name_a6ea08ec_like ON public.auth_group USING btree (name varchar_pattern_ops);


--
-- Name: auth_group_permissions_group_id_b120cbf9; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX auth_group_permissions_group_id_b120cbf9 ON public.auth_group_permissions USING btree (group_id);


--
-- Name: auth_group_permissions_permission_id_84c5c92e; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX auth_group_permissions_permission_id_84c5c92e ON public.auth_group_permissions USING btree (permission_id);


--
-- Name: auth_permission_content_type_id_2f476e4b; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX auth_permission_content_type_id_2f476e4b ON public.auth_permission USING btree (content_type_id);


--
-- Name: bench_items_project_id_ec39087f; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX bench_items_project_id_ec39087f ON public.bench_items USING btree (project_id);


--
-- Name: chat_messages_project_id_a41296f9; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX chat_messages_project_id_a41296f9 ON public.chat_messages USING btree (project_id);


--
-- Name: chat_messages_request_uq; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX chat_messages_request_uq ON public.chat_messages USING btree (project_id, request_id, role) WHERE (request_id IS NOT NULL);


--
-- Name: chat_messages_run_id_483738c5; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX chat_messages_run_id_483738c5 ON public.chat_messages USING btree (run_id);


--
-- Name: django_admin_log_content_type_id_c4bce8eb; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX django_admin_log_content_type_id_c4bce8eb ON public.django_admin_log USING btree (content_type_id);


--
-- Name: django_admin_log_user_id_c564eba6; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX django_admin_log_user_id_c564eba6 ON public.django_admin_log USING btree (user_id);


--
-- Name: django_session_expire_date_a5c62663; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX django_session_expire_date_a5c62663 ON public.django_session USING btree (expire_date);


--
-- Name: django_session_session_key_c0390e0f_like; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX django_session_session_key_c0390e0f_like ON public.django_session USING btree (session_key varchar_pattern_ops);


--
-- Name: documents_project_id_6f29f3ba; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX documents_project_id_6f29f3ba ON public.documents USING btree (project_id);


--
-- Name: documents_run_id_7b6daa14; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX documents_run_id_7b6daa14 ON public.documents USING btree (run_id);


--
-- Name: ingredient_alias_ix1; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ingredient_alias_ix1 ON public.ingredient_alias USING btree (alias_key);


--
-- Name: ingredient_merge_ix1; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ingredient_merge_ix1 ON public.ingredient_merge USING btree (ingredient_id);


--
-- Name: ingredient_name_en_trgm; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ingredient_name_en_trgm ON public.ingredient USING gin (name_en public.gin_trgm_ops);


--
-- Name: ingredient_name_ko_trgm; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ingredient_name_ko_trgm ON public.ingredient USING gin (name_ko public.gin_trgm_ops);


--
-- Name: ingredient_pair_evidence_ix1; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ingredient_pair_evidence_ix1 ON public.ingredient_pair_evidence USING btree (ingredient_a_id, ingredient_b_id);


--
-- Name: ingredient_pair_evidence_ix2; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ingredient_pair_evidence_ix2 ON public.ingredient_pair_evidence USING btree (paper_id);


--
-- Name: ingredient_regulation_ix1; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ingredient_regulation_ix1 ON public.ingredient_regulation USING btree (ingredient_id, jurisdiction_code) WHERE is_current;


--
-- Name: lab_ab_tests_c_note_id_2f075e2f; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX lab_ab_tests_c_note_id_2f075e2f ON public.lab_ab_tests USING btree (c_note_id);


--
-- Name: lab_ab_tests_note_a_id_b6aab60e; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX lab_ab_tests_note_a_id_b6aab60e ON public.lab_ab_tests USING btree (note_a_id);


--
-- Name: lab_ab_tests_note_b_id_bcdec099; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX lab_ab_tests_note_b_id_bcdec099 ON public.lab_ab_tests USING btree (note_b_id);


--
-- Name: lab_ab_tests_project_id_529bd493; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX lab_ab_tests_project_id_529bd493 ON public.lab_ab_tests USING btree (project_id);


--
-- Name: lab_ab_tests_run_id_688837a9; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX lab_ab_tests_run_id_688837a9 ON public.lab_ab_tests USING btree (run_id);


--
-- Name: lab_notes_folder_id_bd23b91a; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX lab_notes_folder_id_bd23b91a ON public.lab_notes USING btree (folder_id);


--
-- Name: lab_notes_project_id_848bc3b4; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX lab_notes_project_id_848bc3b4 ON public.lab_notes USING btree (project_id);


--
-- Name: lab_notes_run_id_8ac8dfec; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX lab_notes_run_id_8ac8dfec ON public.lab_notes USING btree (run_id);


--
-- Name: manufacturer_certification_ix1; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX manufacturer_certification_ix1 ON public.manufacturer_certification USING btree (manufacturer_id);


--
-- Name: manufacturer_certification_ix2; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX manufacturer_certification_ix2 ON public.manufacturer_certification USING btree (manufacturer_site_id);


--
-- Name: manufacturer_ix1; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX manufacturer_ix1 ON public.manufacturer USING btree (company_name);


--
-- Name: manufacturer_matches_document_id_165b2a7f; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX manufacturer_matches_document_id_165b2a7f ON public.manufacturer_matches USING btree (document_id);


--
-- Name: manufacturer_offer_ix1; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX manufacturer_offer_ix1 ON public.manufacturer_offer USING btree (manufacturer_id);


--
-- Name: manufacturer_site_ix1; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX manufacturer_site_ix1 ON public.manufacturer_site USING btree (manufacturer_id);


--
-- Name: marketing_event_ix1; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX marketing_event_ix1 ON public.marketing_event USING btree (country_code, start_date);


--
-- Name: marketing_event_ix2; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX marketing_event_ix2 ON public.marketing_event USING btree (platform, start_date);


--
-- Name: note_folders_project_id_93260a1f; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX note_folders_project_id_93260a1f ON public.note_folders USING btree (project_id);


--
-- Name: paper_card_ix1; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX paper_card_ix1 ON public.paper_card USING btree (paper_id, chunk_no);


--
-- Name: paper_chunk_embedding_ix; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX paper_chunk_embedding_ix ON public.paper_chunk USING hnsw (embedding public.halfvec_cosine_ops);


--
-- Name: paper_chunk_text_ix; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX paper_chunk_text_ix ON public.paper_chunk USING gin (to_tsvector('english'::regconfig, text_en));


--
-- Name: paper_ingredient_ix1; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX paper_ingredient_ix1 ON public.paper_ingredient USING btree (ingredient_id);


--
-- Name: pipeline_run_ix1; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX pipeline_run_ix1 ON public.pipeline_run USING btree (dataset_code, stage, started_at DESC);


--
-- Name: product_ix1; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX product_ix1 ON public.product USING btree (country_code, product_type_code);


--
-- Name: product_monthly_ix1; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX product_monthly_ix1 ON public.product_monthly USING btree (observed_month, units_sold DESC);


--
-- Name: product_review_ix1; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX product_review_ix1 ON public.product_review USING btree (product_id, review_date);


--
-- Name: project_versions_project_id_250d9ec1; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX project_versions_project_id_250d9ec1 ON public.project_versions USING btree (project_id);


--
-- Name: projects_final_note_id_74797c9c; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX projects_final_note_id_74797c9c ON public.projects USING btree (final_note_id);


--
-- Name: projects_user_id_155ff78a; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX projects_user_id_155ff78a ON public.projects USING btree (user_id);


--
-- Name: reference_product_ingredient_ix1; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX reference_product_ingredient_ix1 ON public.reference_product_ingredient USING btree (ingredient_id);


--
-- Name: saved_documents_marketing_doc_id_4a52945a; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX saved_documents_marketing_doc_id_4a52945a ON public.saved_documents USING btree (marketing_doc_id);


--
-- Name: saved_documents_product_doc_id_1028a801; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX saved_documents_product_doc_id_1028a801 ON public.saved_documents USING btree (product_doc_id);


--
-- Name: saved_documents_project_id_bc94e715; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX saved_documents_project_id_bc94e715 ON public.saved_documents USING btree (project_id);


--
-- Name: search_interest_ix1; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX search_interest_ix1 ON public.search_interest USING btree (country_code, keyword_kind, period_start);


--
-- Name: source_file_ix1; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX source_file_ix1 ON public.source_file USING btree (data_source_id, collected_at);


--
-- Name: trade_monthly_ix1; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX trade_monthly_ix1 ON public.trade_monthly USING btree (trade_month, partner_country_code);


--
-- Name: unique_email_ci; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX unique_email_ci ON public.users USING btree (lower((email)::text));


--
-- Name: users_email_0ea73cca_like; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX users_email_0ea73cca_like ON public.users USING btree (email varchar_pattern_ops);


--
-- Name: users_groups_group_id_2f3517aa; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX users_groups_group_id_2f3517aa ON public.users_groups USING btree (group_id);


--
-- Name: users_groups_user_id_f500bee5; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX users_groups_user_id_f500bee5 ON public.users_groups USING btree (user_id);


--
-- Name: users_user_permissions_permission_id_6d08dcd2; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX users_user_permissions_permission_id_6d08dcd2 ON public.users_user_permissions USING btree (permission_id);


--
-- Name: users_user_permissions_user_id_92473840; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX users_user_permissions_user_id_92473840 ON public.users_user_permissions USING btree (user_id);


--
-- Name: radar_scenario radar_scenario_country_code_fkey; Type: FK CONSTRAINT; Schema: mock; Owner: -
--

ALTER TABLE ONLY mock.radar_scenario
    ADD CONSTRAINT radar_scenario_country_code_fkey FOREIGN KEY (country_code) REFERENCES public.country(country_code) ON DELETE RESTRICT;


--
-- Name: radar_scenario radar_scenario_load_run_id_fkey; Type: FK CONSTRAINT; Schema: mock; Owner: -
--

ALTER TABLE ONLY mock.radar_scenario
    ADD CONSTRAINT radar_scenario_load_run_id_fkey FOREIGN KEY (load_run_id) REFERENCES public.pipeline_run(pipeline_run_id) ON DELETE RESTRICT;


--
-- Name: radar_scenario radar_scenario_product_type_code_fkey; Type: FK CONSTRAINT; Schema: mock; Owner: -
--

ALTER TABLE ONLY mock.radar_scenario
    ADD CONSTRAINT radar_scenario_product_type_code_fkey FOREIGN KEY (product_type_code) REFERENCES public.product_type(product_type_code) ON DELETE RESTRICT;


--
-- Name: radar_scenario radar_scenario_source_file_id_fkey; Type: FK CONSTRAINT; Schema: mock; Owner: -
--

ALTER TABLE ONLY mock.radar_scenario
    ADD CONSTRAINT radar_scenario_source_file_id_fkey FOREIGN KEY (source_file_id) REFERENCES public.source_file(source_file_id) ON DELETE RESTRICT;


--
-- Name: radar_week radar_week_radar_scenario_id_fkey; Type: FK CONSTRAINT; Schema: mock; Owner: -
--

ALTER TABLE ONLY mock.radar_week
    ADD CONSTRAINT radar_week_radar_scenario_id_fkey FOREIGN KEY (radar_scenario_id) REFERENCES mock.radar_scenario(radar_scenario_id) ON DELETE CASCADE;


--
-- Name: ad_expression_rule ad_expression_rule_jurisdiction_code_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ad_expression_rule
    ADD CONSTRAINT ad_expression_rule_jurisdiction_code_fkey FOREIGN KEY (jurisdiction_code) REFERENCES public.jurisdiction(jurisdiction_code) ON DELETE RESTRICT;


--
-- Name: ad_expression_rule ad_expression_rule_load_run_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ad_expression_rule
    ADD CONSTRAINT ad_expression_rule_load_run_id_fkey FOREIGN KEY (load_run_id) REFERENCES public.pipeline_run(pipeline_run_id) ON DELETE RESTRICT;


--
-- Name: ad_expression_rule ad_expression_rule_source_file_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ad_expression_rule
    ADD CONSTRAINT ad_expression_rule_source_file_id_fkey FOREIGN KEY (source_file_id) REFERENCES public.source_file(source_file_id) ON DELETE RESTRICT;


--
-- Name: ai_runs ai_runs_parent_run_id_b93984ec_fk_ai_runs_run_id; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ai_runs
    ADD CONSTRAINT ai_runs_parent_run_id_b93984ec_fk_ai_runs_run_id FOREIGN KEY (parent_run_id) REFERENCES public.ai_runs(run_id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: ai_runs ai_runs_project_id_51153d29_fk_projects_project_id; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ai_runs
    ADD CONSTRAINT ai_runs_project_id_51153d29_fk_projects_project_id FOREIGN KEY (project_id) REFERENCES public.projects(project_id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: ai_runs ai_runs_user_id_b1bc2195_fk_users_id; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ai_runs
    ADD CONSTRAINT ai_runs_user_id_b1bc2195_fk_users_id FOREIGN KEY (user_id) REFERENCES public.users(id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: ai_usage ai_usage_user_id_f0e331fd_fk_users_id; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ai_usage
    ADD CONSTRAINT ai_usage_user_id_f0e331fd_fk_users_id FOREIGN KEY (user_id) REFERENCES public.users(id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: auth_group_permissions auth_group_permissio_permission_id_84c5c92e_fk_auth_perm; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.auth_group_permissions
    ADD CONSTRAINT auth_group_permissio_permission_id_84c5c92e_fk_auth_perm FOREIGN KEY (permission_id) REFERENCES public.auth_permission(id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: auth_group_permissions auth_group_permissions_group_id_b120cbf9_fk_auth_group_id; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.auth_group_permissions
    ADD CONSTRAINT auth_group_permissions_group_id_b120cbf9_fk_auth_group_id FOREIGN KEY (group_id) REFERENCES public.auth_group(id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: auth_permission auth_permission_content_type_id_2f476e4b_fk_django_co; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.auth_permission
    ADD CONSTRAINT auth_permission_content_type_id_2f476e4b_fk_django_co FOREIGN KEY (content_type_id) REFERENCES public.django_content_type(id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: bench_items bench_items_ingredient_fk; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.bench_items
    ADD CONSTRAINT bench_items_ingredient_fk FOREIGN KEY (ingredient_id) REFERENCES public.ingredient(ingredient_id);


--
-- Name: bench_items bench_items_project_id_ec39087f_fk_projects_project_id; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.bench_items
    ADD CONSTRAINT bench_items_project_id_ec39087f_fk_projects_project_id FOREIGN KEY (project_id) REFERENCES public.projects(project_id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: chat_messages chat_messages_project_id_a41296f9_fk_projects_project_id; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.chat_messages
    ADD CONSTRAINT chat_messages_project_id_a41296f9_fk_projects_project_id FOREIGN KEY (project_id) REFERENCES public.projects(project_id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: chat_messages chat_messages_run_id_483738c5_fk_ai_runs_run_id; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.chat_messages
    ADD CONSTRAINT chat_messages_run_id_483738c5_fk_ai_runs_run_id FOREIGN KEY (run_id) REFERENCES public.ai_runs(run_id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: country country_bloc_code_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.country
    ADD CONSTRAINT country_bloc_code_fkey FOREIGN KEY (bloc_code) REFERENCES public.jurisdiction(jurisdiction_code) ON DELETE RESTRICT;


--
-- Name: django_admin_log django_admin_log_content_type_id_c4bce8eb_fk_django_co; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.django_admin_log
    ADD CONSTRAINT django_admin_log_content_type_id_c4bce8eb_fk_django_co FOREIGN KEY (content_type_id) REFERENCES public.django_content_type(id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: django_admin_log django_admin_log_user_id_c564eba6_fk_users_id; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.django_admin_log
    ADD CONSTRAINT django_admin_log_user_id_c564eba6_fk_users_id FOREIGN KEY (user_id) REFERENCES public.users(id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: documents documents_project_id_6f29f3ba_fk_projects_project_id; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.documents
    ADD CONSTRAINT documents_project_id_6f29f3ba_fk_projects_project_id FOREIGN KEY (project_id) REFERENCES public.projects(project_id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: documents documents_run_id_7b6daa14_fk_ai_runs_run_id; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.documents
    ADD CONSTRAINT documents_run_id_7b6daa14_fk_ai_runs_run_id FOREIGN KEY (run_id) REFERENCES public.ai_runs(run_id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: ingredient_alias ingredient_alias_ingredient_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ingredient_alias
    ADD CONSTRAINT ingredient_alias_ingredient_id_fkey FOREIGN KEY (ingredient_id) REFERENCES public.ingredient(ingredient_id) ON DELETE RESTRICT;


--
-- Name: ingredient_alias ingredient_alias_load_run_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ingredient_alias
    ADD CONSTRAINT ingredient_alias_load_run_id_fkey FOREIGN KEY (load_run_id) REFERENCES public.pipeline_run(pipeline_run_id) ON DELETE RESTRICT;


--
-- Name: ingredient_alias ingredient_alias_source_file_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ingredient_alias
    ADD CONSTRAINT ingredient_alias_source_file_id_fkey FOREIGN KEY (source_file_id) REFERENCES public.source_file(source_file_id) ON DELETE RESTRICT;


--
-- Name: ingredient ingredient_load_run_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ingredient
    ADD CONSTRAINT ingredient_load_run_id_fkey FOREIGN KEY (load_run_id) REFERENCES public.pipeline_run(pipeline_run_id) ON DELETE RESTRICT;


--
-- Name: ingredient_merge ingredient_merge_ingredient_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ingredient_merge
    ADD CONSTRAINT ingredient_merge_ingredient_id_fkey FOREIGN KEY (ingredient_id) REFERENCES public.ingredient(ingredient_id) ON DELETE RESTRICT;


--
-- Name: ingredient_merge ingredient_merge_load_run_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ingredient_merge
    ADD CONSTRAINT ingredient_merge_load_run_id_fkey FOREIGN KEY (load_run_id) REFERENCES public.pipeline_run(pipeline_run_id) ON DELETE RESTRICT;


--
-- Name: ingredient_pair_evidence ingredient_pair_evidence_ingredient_a_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ingredient_pair_evidence
    ADD CONSTRAINT ingredient_pair_evidence_ingredient_a_id_fkey FOREIGN KEY (ingredient_a_id) REFERENCES public.ingredient(ingredient_id) ON DELETE RESTRICT;


--
-- Name: ingredient_pair_evidence ingredient_pair_evidence_ingredient_b_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ingredient_pair_evidence
    ADD CONSTRAINT ingredient_pair_evidence_ingredient_b_id_fkey FOREIGN KEY (ingredient_b_id) REFERENCES public.ingredient(ingredient_id) ON DELETE RESTRICT;


--
-- Name: ingredient_pair_evidence ingredient_pair_evidence_load_run_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ingredient_pair_evidence
    ADD CONSTRAINT ingredient_pair_evidence_load_run_id_fkey FOREIGN KEY (load_run_id) REFERENCES public.pipeline_run(pipeline_run_id) ON DELETE RESTRICT;


--
-- Name: ingredient_pair_evidence ingredient_pair_evidence_paper_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ingredient_pair_evidence
    ADD CONSTRAINT ingredient_pair_evidence_paper_id_fkey FOREIGN KEY (paper_id) REFERENCES public.paper(paper_id) ON DELETE RESTRICT;


--
-- Name: ingredient_pair_evidence ingredient_pair_evidence_source_file_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ingredient_pair_evidence
    ADD CONSTRAINT ingredient_pair_evidence_source_file_id_fkey FOREIGN KEY (source_file_id) REFERENCES public.source_file(source_file_id) ON DELETE RESTRICT;


--
-- Name: ingredient_regulation ingredient_regulation_ingredient_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ingredient_regulation
    ADD CONSTRAINT ingredient_regulation_ingredient_id_fkey FOREIGN KEY (ingredient_id) REFERENCES public.ingredient(ingredient_id) ON DELETE RESTRICT;


--
-- Name: ingredient_regulation ingredient_regulation_jurisdiction_code_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ingredient_regulation
    ADD CONSTRAINT ingredient_regulation_jurisdiction_code_fkey FOREIGN KEY (jurisdiction_code) REFERENCES public.jurisdiction(jurisdiction_code) ON DELETE RESTRICT;


--
-- Name: ingredient_regulation ingredient_regulation_load_run_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ingredient_regulation
    ADD CONSTRAINT ingredient_regulation_load_run_id_fkey FOREIGN KEY (load_run_id) REFERENCES public.pipeline_run(pipeline_run_id) ON DELETE RESTRICT;


--
-- Name: ingredient_regulation ingredient_regulation_source_file_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ingredient_regulation
    ADD CONSTRAINT ingredient_regulation_source_file_id_fkey FOREIGN KEY (source_file_id) REFERENCES public.source_file(source_file_id) ON DELETE RESTRICT;


--
-- Name: ingredient ingredient_source_file_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ingredient
    ADD CONSTRAINT ingredient_source_file_id_fkey FOREIGN KEY (source_file_id) REFERENCES public.source_file(source_file_id) ON DELETE RESTRICT;


--
-- Name: lab_ab_tests lab_ab_tests_c_note_id_2f075e2f_fk_lab_notes_note_id; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.lab_ab_tests
    ADD CONSTRAINT lab_ab_tests_c_note_id_2f075e2f_fk_lab_notes_note_id FOREIGN KEY (c_note_id) REFERENCES public.lab_notes(note_id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: lab_ab_tests lab_ab_tests_note_a_id_b6aab60e_fk_lab_notes_note_id; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.lab_ab_tests
    ADD CONSTRAINT lab_ab_tests_note_a_id_b6aab60e_fk_lab_notes_note_id FOREIGN KEY (note_a_id) REFERENCES public.lab_notes(note_id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: lab_ab_tests lab_ab_tests_note_b_id_bcdec099_fk_lab_notes_note_id; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.lab_ab_tests
    ADD CONSTRAINT lab_ab_tests_note_b_id_bcdec099_fk_lab_notes_note_id FOREIGN KEY (note_b_id) REFERENCES public.lab_notes(note_id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: lab_ab_tests lab_ab_tests_project_id_529bd493_fk_projects_project_id; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.lab_ab_tests
    ADD CONSTRAINT lab_ab_tests_project_id_529bd493_fk_projects_project_id FOREIGN KEY (project_id) REFERENCES public.projects(project_id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: lab_ab_tests lab_ab_tests_run_id_688837a9_fk_ai_runs_run_id; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.lab_ab_tests
    ADD CONSTRAINT lab_ab_tests_run_id_688837a9_fk_ai_runs_run_id FOREIGN KEY (run_id) REFERENCES public.ai_runs(run_id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: lab_notes lab_notes_folder_id_bd23b91a_fk_note_folders_folder_id; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.lab_notes
    ADD CONSTRAINT lab_notes_folder_id_bd23b91a_fk_note_folders_folder_id FOREIGN KEY (folder_id) REFERENCES public.note_folders(folder_id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: lab_notes lab_notes_project_id_848bc3b4_fk_projects_project_id; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.lab_notes
    ADD CONSTRAINT lab_notes_project_id_848bc3b4_fk_projects_project_id FOREIGN KEY (project_id) REFERENCES public.projects(project_id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: lab_notes lab_notes_run_id_8ac8dfec_fk_ai_runs_run_id; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.lab_notes
    ADD CONSTRAINT lab_notes_run_id_8ac8dfec_fk_ai_runs_run_id FOREIGN KEY (run_id) REFERENCES public.ai_runs(run_id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: manufacturer_certification manufacturer_certification_load_run_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.manufacturer_certification
    ADD CONSTRAINT manufacturer_certification_load_run_id_fkey FOREIGN KEY (load_run_id) REFERENCES public.pipeline_run(pipeline_run_id) ON DELETE RESTRICT;


--
-- Name: manufacturer_certification manufacturer_certification_manufacturer_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.manufacturer_certification
    ADD CONSTRAINT manufacturer_certification_manufacturer_id_fkey FOREIGN KEY (manufacturer_id) REFERENCES public.manufacturer(manufacturer_id) ON DELETE RESTRICT;


--
-- Name: manufacturer_certification manufacturer_certification_manufacturer_site_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.manufacturer_certification
    ADD CONSTRAINT manufacturer_certification_manufacturer_site_id_fkey FOREIGN KEY (manufacturer_site_id) REFERENCES public.manufacturer_site(manufacturer_site_id) ON DELETE RESTRICT;


--
-- Name: manufacturer_certification manufacturer_certification_source_file_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.manufacturer_certification
    ADD CONSTRAINT manufacturer_certification_source_file_id_fkey FOREIGN KEY (source_file_id) REFERENCES public.source_file(source_file_id) ON DELETE RESTRICT;


--
-- Name: manufacturer manufacturer_country_code_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.manufacturer
    ADD CONSTRAINT manufacturer_country_code_fkey FOREIGN KEY (country_code) REFERENCES public.country(country_code) ON DELETE RESTRICT;


--
-- Name: manufacturer manufacturer_load_run_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.manufacturer
    ADD CONSTRAINT manufacturer_load_run_id_fkey FOREIGN KEY (load_run_id) REFERENCES public.pipeline_run(pipeline_run_id) ON DELETE RESTRICT;


--
-- Name: manufacturer_matches manufacturer_matches_document_id_165b2a7f_fk_documents; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.manufacturer_matches
    ADD CONSTRAINT manufacturer_matches_document_id_165b2a7f_fk_documents FOREIGN KEY (document_id) REFERENCES public.documents(document_id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: manufacturer_matches manufacturer_matches_maker_fk; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.manufacturer_matches
    ADD CONSTRAINT manufacturer_matches_maker_fk FOREIGN KEY (manufacturer_id) REFERENCES public.manufacturer(manufacturer_id);


--
-- Name: manufacturer_offer manufacturer_offer_load_run_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.manufacturer_offer
    ADD CONSTRAINT manufacturer_offer_load_run_id_fkey FOREIGN KEY (load_run_id) REFERENCES public.pipeline_run(pipeline_run_id) ON DELETE RESTRICT;


--
-- Name: manufacturer_offer manufacturer_offer_manufacturer_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.manufacturer_offer
    ADD CONSTRAINT manufacturer_offer_manufacturer_id_fkey FOREIGN KEY (manufacturer_id) REFERENCES public.manufacturer(manufacturer_id) ON DELETE RESTRICT;


--
-- Name: manufacturer_offer manufacturer_offer_source_file_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.manufacturer_offer
    ADD CONSTRAINT manufacturer_offer_source_file_id_fkey FOREIGN KEY (source_file_id) REFERENCES public.source_file(source_file_id) ON DELETE RESTRICT;


--
-- Name: manufacturer_site manufacturer_site_load_run_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.manufacturer_site
    ADD CONSTRAINT manufacturer_site_load_run_id_fkey FOREIGN KEY (load_run_id) REFERENCES public.pipeline_run(pipeline_run_id) ON DELETE RESTRICT;


--
-- Name: manufacturer_site manufacturer_site_manufacturer_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.manufacturer_site
    ADD CONSTRAINT manufacturer_site_manufacturer_id_fkey FOREIGN KEY (manufacturer_id) REFERENCES public.manufacturer(manufacturer_id) ON DELETE RESTRICT;


--
-- Name: manufacturer_site manufacturer_site_source_file_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.manufacturer_site
    ADD CONSTRAINT manufacturer_site_source_file_id_fkey FOREIGN KEY (source_file_id) REFERENCES public.source_file(source_file_id) ON DELETE RESTRICT;


--
-- Name: manufacturer manufacturer_source_file_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.manufacturer
    ADD CONSTRAINT manufacturer_source_file_id_fkey FOREIGN KEY (source_file_id) REFERENCES public.source_file(source_file_id) ON DELETE RESTRICT;


--
-- Name: market_indicators market_indicators_country_code_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.market_indicators
    ADD CONSTRAINT market_indicators_country_code_fkey FOREIGN KEY (country_code) REFERENCES public.country(country_code) ON DELETE RESTRICT;


--
-- Name: market_indicators market_indicators_forecast_run_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.market_indicators
    ADD CONSTRAINT market_indicators_forecast_run_id_fkey FOREIGN KEY (forecast_run_id) REFERENCES public.pipeline_run(pipeline_run_id) ON DELETE RESTRICT;


--
-- Name: market_indicators market_indicators_input_load_run_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.market_indicators
    ADD CONSTRAINT market_indicators_input_load_run_id_fkey FOREIGN KEY (input_load_run_id) REFERENCES public.pipeline_run(pipeline_run_id) ON DELETE RESTRICT;


--
-- Name: market_size_yearly market_size_yearly_country_code_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.market_size_yearly
    ADD CONSTRAINT market_size_yearly_country_code_fkey FOREIGN KEY (country_code) REFERENCES public.country(country_code) ON DELETE RESTRICT;


--
-- Name: market_size_yearly market_size_yearly_data_source_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.market_size_yearly
    ADD CONSTRAINT market_size_yearly_data_source_id_fkey FOREIGN KEY (data_source_id) REFERENCES public.data_source(data_source_id) ON DELETE RESTRICT;


--
-- Name: market_size_yearly market_size_yearly_load_run_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.market_size_yearly
    ADD CONSTRAINT market_size_yearly_load_run_id_fkey FOREIGN KEY (load_run_id) REFERENCES public.pipeline_run(pipeline_run_id) ON DELETE RESTRICT;


--
-- Name: market_size_yearly market_size_yearly_source_file_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.market_size_yearly
    ADD CONSTRAINT market_size_yearly_source_file_id_fkey FOREIGN KEY (source_file_id) REFERENCES public.source_file(source_file_id) ON DELETE RESTRICT;


--
-- Name: marketing_event marketing_event_country_code_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.marketing_event
    ADD CONSTRAINT marketing_event_country_code_fkey FOREIGN KEY (country_code) REFERENCES public.country(country_code) ON DELETE RESTRICT;


--
-- Name: marketing_event marketing_event_load_run_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.marketing_event
    ADD CONSTRAINT marketing_event_load_run_id_fkey FOREIGN KEY (load_run_id) REFERENCES public.pipeline_run(pipeline_run_id) ON DELETE RESTRICT;


--
-- Name: marketing_event marketing_event_source_file_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.marketing_event
    ADD CONSTRAINT marketing_event_source_file_id_fkey FOREIGN KEY (source_file_id) REFERENCES public.source_file(source_file_id) ON DELETE RESTRICT;


--
-- Name: note_folders note_folders_project_id_93260a1f_fk_projects_project_id; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.note_folders
    ADD CONSTRAINT note_folders_project_id_93260a1f_fk_projects_project_id FOREIGN KEY (project_id) REFERENCES public.projects(project_id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: paper_card paper_card_ingredient_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.paper_card
    ADD CONSTRAINT paper_card_ingredient_id_fkey FOREIGN KEY (ingredient_id) REFERENCES public.ingredient(ingredient_id) ON DELETE RESTRICT;


--
-- Name: paper_card paper_card_load_run_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.paper_card
    ADD CONSTRAINT paper_card_load_run_id_fkey FOREIGN KEY (load_run_id) REFERENCES public.pipeline_run(pipeline_run_id) ON DELETE RESTRICT;


--
-- Name: paper_card paper_card_paper_id_chunk_no_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.paper_card
    ADD CONSTRAINT paper_card_paper_id_chunk_no_fkey FOREIGN KEY (paper_id, chunk_no) REFERENCES public.paper_chunk(paper_id, chunk_no) ON DELETE CASCADE;


--
-- Name: paper_chunk paper_chunk_load_run_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.paper_chunk
    ADD CONSTRAINT paper_chunk_load_run_id_fkey FOREIGN KEY (load_run_id) REFERENCES public.pipeline_run(pipeline_run_id) ON DELETE RESTRICT;


--
-- Name: paper_chunk paper_chunk_paper_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.paper_chunk
    ADD CONSTRAINT paper_chunk_paper_id_fkey FOREIGN KEY (paper_id) REFERENCES public.paper(paper_id) ON DELETE CASCADE;


--
-- Name: paper_ingredient paper_ingredient_ingredient_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.paper_ingredient
    ADD CONSTRAINT paper_ingredient_ingredient_id_fkey FOREIGN KEY (ingredient_id) REFERENCES public.ingredient(ingredient_id) ON DELETE RESTRICT;


--
-- Name: paper_ingredient paper_ingredient_load_run_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.paper_ingredient
    ADD CONSTRAINT paper_ingredient_load_run_id_fkey FOREIGN KEY (load_run_id) REFERENCES public.pipeline_run(pipeline_run_id) ON DELETE RESTRICT;


--
-- Name: paper_ingredient paper_ingredient_paper_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.paper_ingredient
    ADD CONSTRAINT paper_ingredient_paper_id_fkey FOREIGN KEY (paper_id) REFERENCES public.paper(paper_id) ON DELETE RESTRICT;


--
-- Name: paper paper_load_run_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.paper
    ADD CONSTRAINT paper_load_run_id_fkey FOREIGN KEY (load_run_id) REFERENCES public.pipeline_run(pipeline_run_id) ON DELETE RESTRICT;


--
-- Name: paper paper_source_file_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.paper
    ADD CONSTRAINT paper_source_file_id_fkey FOREIGN KEY (source_file_id) REFERENCES public.source_file(source_file_id) ON DELETE RESTRICT;


--
-- Name: pipeline_run pipeline_run_parent_run_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.pipeline_run
    ADD CONSTRAINT pipeline_run_parent_run_id_fkey FOREIGN KEY (parent_run_id) REFERENCES public.pipeline_run(pipeline_run_id) ON DELETE RESTRICT;


--
-- Name: product product_country_code_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.product
    ADD CONSTRAINT product_country_code_fkey FOREIGN KEY (country_code) REFERENCES public.country(country_code) ON DELETE RESTRICT;


--
-- Name: product product_load_run_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.product
    ADD CONSTRAINT product_load_run_id_fkey FOREIGN KEY (load_run_id) REFERENCES public.pipeline_run(pipeline_run_id) ON DELETE RESTRICT;


--
-- Name: product_monthly product_monthly_load_run_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.product_monthly
    ADD CONSTRAINT product_monthly_load_run_id_fkey FOREIGN KEY (load_run_id) REFERENCES public.pipeline_run(pipeline_run_id) ON DELETE RESTRICT;


--
-- Name: product_monthly product_monthly_product_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.product_monthly
    ADD CONSTRAINT product_monthly_product_id_fkey FOREIGN KEY (product_id) REFERENCES public.product(product_id) ON DELETE RESTRICT;


--
-- Name: product_monthly product_monthly_source_file_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.product_monthly
    ADD CONSTRAINT product_monthly_source_file_id_fkey FOREIGN KEY (source_file_id) REFERENCES public.source_file(source_file_id) ON DELETE RESTRICT;


--
-- Name: product product_product_type_code_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.product
    ADD CONSTRAINT product_product_type_code_fkey FOREIGN KEY (product_type_code) REFERENCES public.product_type(product_type_code) ON DELETE RESTRICT;


--
-- Name: product_review product_review_load_run_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.product_review
    ADD CONSTRAINT product_review_load_run_id_fkey FOREIGN KEY (load_run_id) REFERENCES public.pipeline_run(pipeline_run_id) ON DELETE RESTRICT;


--
-- Name: product_review product_review_product_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.product_review
    ADD CONSTRAINT product_review_product_id_fkey FOREIGN KEY (product_id) REFERENCES public.product(product_id) ON DELETE RESTRICT;


--
-- Name: product_review product_review_source_file_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.product_review
    ADD CONSTRAINT product_review_source_file_id_fkey FOREIGN KEY (source_file_id) REFERENCES public.source_file(source_file_id) ON DELETE RESTRICT;


--
-- Name: product product_source_file_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.product
    ADD CONSTRAINT product_source_file_id_fkey FOREIGN KEY (source_file_id) REFERENCES public.source_file(source_file_id) ON DELETE RESTRICT;


--
-- Name: project_versions project_versions_country_fk; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.project_versions
    ADD CONSTRAINT project_versions_country_fk FOREIGN KEY (target_country) REFERENCES public.country(country_code);


--
-- Name: project_versions project_versions_project_id_250d9ec1_fk_projects_project_id; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.project_versions
    ADD CONSTRAINT project_versions_project_id_250d9ec1_fk_projects_project_id FOREIGN KEY (project_id) REFERENCES public.projects(project_id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: projects projects_country_fk; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.projects
    ADD CONSTRAINT projects_country_fk FOREIGN KEY (target_country) REFERENCES public.country(country_code);


--
-- Name: projects projects_final_note_id_74797c9c_fk_lab_notes_note_id; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.projects
    ADD CONSTRAINT projects_final_note_id_74797c9c_fk_lab_notes_note_id FOREIGN KEY (final_note_id) REFERENCES public.lab_notes(note_id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: projects projects_product_type_fk; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.projects
    ADD CONSTRAINT projects_product_type_fk FOREIGN KEY (product_type) REFERENCES public.product_type(product_type_code);


--
-- Name: projects projects_user_id_155ff78a_fk_users_id; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.projects
    ADD CONSTRAINT projects_user_id_155ff78a_fk_users_id FOREIGN KEY (user_id) REFERENCES public.users(id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: reference_product_ingredient reference_product_ingredient_barcode_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.reference_product_ingredient
    ADD CONSTRAINT reference_product_ingredient_barcode_fkey FOREIGN KEY (barcode) REFERENCES public.reference_product(barcode) ON DELETE CASCADE;


--
-- Name: reference_product_ingredient reference_product_ingredient_ingredient_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.reference_product_ingredient
    ADD CONSTRAINT reference_product_ingredient_ingredient_id_fkey FOREIGN KEY (ingredient_id) REFERENCES public.ingredient(ingredient_id) ON DELETE RESTRICT;


--
-- Name: reference_product reference_product_load_run_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.reference_product
    ADD CONSTRAINT reference_product_load_run_id_fkey FOREIGN KEY (load_run_id) REFERENCES public.pipeline_run(pipeline_run_id) ON DELETE RESTRICT;


--
-- Name: reference_product reference_product_source_file_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.reference_product
    ADD CONSTRAINT reference_product_source_file_id_fkey FOREIGN KEY (source_file_id) REFERENCES public.source_file(source_file_id) ON DELETE RESTRICT;


--
-- Name: saved_documents saved_documents_marketing_doc_id_4a52945a_fk_documents; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.saved_documents
    ADD CONSTRAINT saved_documents_marketing_doc_id_4a52945a_fk_documents FOREIGN KEY (marketing_doc_id) REFERENCES public.documents(document_id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: saved_documents saved_documents_product_doc_id_1028a801_fk_documents; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.saved_documents
    ADD CONSTRAINT saved_documents_product_doc_id_1028a801_fk_documents FOREIGN KEY (product_doc_id) REFERENCES public.documents(document_id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: saved_documents saved_documents_project_id_bc94e715_fk_projects_project_id; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.saved_documents
    ADD CONSTRAINT saved_documents_project_id_bc94e715_fk_projects_project_id FOREIGN KEY (project_id) REFERENCES public.projects(project_id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: search_interest search_interest_country_code_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.search_interest
    ADD CONSTRAINT search_interest_country_code_fkey FOREIGN KEY (country_code) REFERENCES public.country(country_code) ON DELETE RESTRICT;


--
-- Name: search_interest search_interest_load_run_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.search_interest
    ADD CONSTRAINT search_interest_load_run_id_fkey FOREIGN KEY (load_run_id) REFERENCES public.pipeline_run(pipeline_run_id) ON DELETE RESTRICT;


--
-- Name: search_interest search_interest_product_type_code_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.search_interest
    ADD CONSTRAINT search_interest_product_type_code_fkey FOREIGN KEY (product_type_code) REFERENCES public.product_type(product_type_code) ON DELETE RESTRICT;


--
-- Name: search_interest search_interest_source_file_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.search_interest
    ADD CONSTRAINT search_interest_source_file_id_fkey FOREIGN KEY (source_file_id) REFERENCES public.source_file(source_file_id) ON DELETE RESTRICT;


--
-- Name: source_file source_file_collect_run_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.source_file
    ADD CONSTRAINT source_file_collect_run_id_fkey FOREIGN KEY (collect_run_id) REFERENCES public.pipeline_run(pipeline_run_id) ON DELETE RESTRICT;


--
-- Name: source_file source_file_data_source_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.source_file
    ADD CONSTRAINT source_file_data_source_id_fkey FOREIGN KEY (data_source_id) REFERENCES public.data_source(data_source_id) ON DELETE RESTRICT;


--
-- Name: trade_monthly trade_monthly_load_run_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.trade_monthly
    ADD CONSTRAINT trade_monthly_load_run_id_fkey FOREIGN KEY (load_run_id) REFERENCES public.pipeline_run(pipeline_run_id) ON DELETE RESTRICT;


--
-- Name: trade_monthly trade_monthly_partner_country_code_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.trade_monthly
    ADD CONSTRAINT trade_monthly_partner_country_code_fkey FOREIGN KEY (partner_country_code) REFERENCES public.country(country_code) ON DELETE RESTRICT;


--
-- Name: trade_monthly trade_monthly_reporter_country_code_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.trade_monthly
    ADD CONSTRAINT trade_monthly_reporter_country_code_fkey FOREIGN KEY (reporter_country_code) REFERENCES public.country(country_code) ON DELETE RESTRICT;


--
-- Name: trade_monthly trade_monthly_source_file_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.trade_monthly
    ADD CONSTRAINT trade_monthly_source_file_id_fkey FOREIGN KEY (source_file_id) REFERENCES public.source_file(source_file_id) ON DELETE RESTRICT;


--
-- Name: users_groups users_groups_group_id_2f3517aa_fk_auth_group_id; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.users_groups
    ADD CONSTRAINT users_groups_group_id_2f3517aa_fk_auth_group_id FOREIGN KEY (group_id) REFERENCES public.auth_group(id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: users_groups users_groups_user_id_f500bee5_fk_users_id; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.users_groups
    ADD CONSTRAINT users_groups_user_id_f500bee5_fk_users_id FOREIGN KEY (user_id) REFERENCES public.users(id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: users_user_permissions users_user_permissio_permission_id_6d08dcd2_fk_auth_perm; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.users_user_permissions
    ADD CONSTRAINT users_user_permissio_permission_id_6d08dcd2_fk_auth_perm FOREIGN KEY (permission_id) REFERENCES public.auth_permission(id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: users_user_permissions users_user_permissions_user_id_92473840_fk_users_id; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.users_user_permissions
    ADD CONSTRAINT users_user_permissions_user_id_92473840_fk_users_id FOREIGN KEY (user_id) REFERENCES public.users(id) DEFERRABLE INITIALLY DEFERRED;


--
-- PostgreSQL database dump complete
--
