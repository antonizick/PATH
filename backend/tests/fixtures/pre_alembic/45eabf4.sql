SET statement_timeout = 0;
SET lock_timeout = 0;
SET idle_in_transaction_session_timeout = 0;
SET client_encoding = 'UTF8';
SET standard_conforming_strings = on;
SELECT pg_catalog.set_config('search_path', '', false);
SET check_function_bodies = false;
SET xmloption = content;
SET client_min_messages = warning;
SET row_security = off;
CREATE TYPE public.assessmentkind AS ENUM (
    'mcq',
    'short_answer',
    'essay'
);
CREATE TYPE public.assetkind AS ENUM (
    'slides',
    'video'
);
CREATE TYPE public.assetstatus AS ENUM (
    'pending',
    'building',
    'ready',
    'failed',
    'stale'
);
CREATE TYPE public.curriculumstatus AS ENUM (
    'draft',
    'active',
    'published',
    'archived'
);
CREATE TYPE public.lessonstatus AS ENUM (
    'pending',
    'compiling',
    'ready',
    'failed'
);
CREATE TYPE public.role AS ENUM (
    'admin',
    'user'
);
CREATE TYPE public.sessiontype AS ENUM (
    'design',
    'professor',
    'general'
);
CREATE TYPE public.sourcekind AS ENUM (
    'pdf',
    'docx',
    'pptx',
    'xlsx',
    'txt',
    'md',
    'url',
    'web_search'
);
CREATE TYPE public.sourceorigin AS ENUM (
    'upload',
    'web',
    'generated'
);
CREATE TYPE public.sourcestatus AS ENUM (
    'pending',
    'extracting',
    'chunked',
    'embedded',
    'failed'
);
SET default_tablespace = '';
SET default_table_access_method = heap;
CREATE TABLE public.activity_logs (
    id integer NOT NULL,
    user_id integer,
    action character varying NOT NULL,
    resource_type character varying,
    resource_id integer,
    description character varying NOT NULL,
    extra_data jsonb,
    ip_address character varying,
    created_at timestamp without time zone NOT NULL
);
CREATE SEQUENCE public.activity_logs_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;
ALTER SEQUENCE public.activity_logs_id_seq OWNED BY public.activity_logs.id;
CREATE TABLE public.assessments (
    id integer NOT NULL,
    owner_id integer NOT NULL,
    curriculum_id integer,
    title character varying NOT NULL,
    kind public.assessmentkind NOT NULL,
    topic character varying NOT NULL,
    bloom_level character varying NOT NULL,
    items jsonb,
    responses jsonb,
    performance_vector jsonb,
    score double precision,
    completed boolean NOT NULL,
    suppressed boolean NOT NULL,
    parent_id integer,
    action_origin character varying,
    generation_params jsonb,
    created_at timestamp without time zone NOT NULL,
    updated_at timestamp without time zone NOT NULL
);
CREATE SEQUENCE public.assessments_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;
ALTER SEQUENCE public.assessments_id_seq OWNED BY public.assessments.id;
CREATE TABLE public.backups (
    id integer NOT NULL,
    owner_id integer,
    label character varying NOT NULL,
    location character varying NOT NULL,
    size_bytes integer NOT NULL,
    created_at timestamp without time zone NOT NULL
);
CREATE SEQUENCE public.backups_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;
ALTER SEQUENCE public.backups_id_seq OWNED BY public.backups.id;
CREATE TABLE public.banner_announcement (
    id integer NOT NULL,
    html_content text,
    is_enabled boolean NOT NULL,
    version integer NOT NULL,
    updated_at timestamp without time zone NOT NULL,
    updated_by_id integer
);
CREATE SEQUENCE public.banner_announcement_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;
ALTER SEQUENCE public.banner_announcement_id_seq OWNED BY public.banner_announcement.id;
CREATE TABLE public.budget_defaults (
    id integer NOT NULL,
    storage_quota_mb_default integer NOT NULL,
    ai_curriculum_builds_limit_default integer NOT NULL,
    ai_slideshow_builds_limit_default integer NOT NULL,
    ai_video_builds_limit_default integer NOT NULL,
    ai_test_generations_limit_default integer NOT NULL,
    ai_professor_turns_limit_default integer NOT NULL,
    updated_at timestamp without time zone NOT NULL
);
CREATE SEQUENCE public.budget_defaults_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;
ALTER SEQUENCE public.budget_defaults_id_seq OWNED BY public.budget_defaults.id;
CREATE TABLE public.bulletin_items (
    id integer NOT NULL,
    curriculum_id integer NOT NULL,
    publisher_id integer NOT NULL,
    title character varying NOT NULL,
    summary text,
    rating_sum integer NOT NULL,
    rating_count integer NOT NULL,
    fork_count integer NOT NULL,
    snapshot jsonb,
    created_at timestamp without time zone NOT NULL
);
CREATE SEQUENCE public.bulletin_items_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;
ALTER SEQUENCE public.bulletin_items_id_seq OWNED BY public.bulletin_items.id;
CREATE TABLE public.curricula (
    id integer NOT NULL,
    owner_id integer NOT NULL,
    title character varying NOT NULL,
    subject character varying NOT NULL,
    description text,
    structure jsonb,
    version integer NOT NULL,
    granularity character varying NOT NULL,
    pedagogy jsonb,
    resources jsonb,
    status public.curriculumstatus NOT NULL,
    published boolean NOT NULL,
    created_at timestamp without time zone NOT NULL,
    updated_at timestamp without time zone NOT NULL
);
CREATE SEQUENCE public.curricula_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;
ALTER SEQUENCE public.curricula_id_seq OWNED BY public.curricula.id;
CREATE TABLE public.curriculum_logs (
    id integer NOT NULL,
    user_id integer NOT NULL,
    curriculum_id integer,
    operation character varying NOT NULL,
    status character varying NOT NULL,
    started_at timestamp without time zone NOT NULL,
    ended_at timestamp without time zone,
    duration_ms double precision NOT NULL,
    context jsonb,
    checkpoints jsonb,
    llm_calls jsonb,
    result_preview character varying,
    structure_generated boolean NOT NULL,
    error character varying
);
CREATE SEQUENCE public.curriculum_logs_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;
ALTER SEQUENCE public.curriculum_logs_id_seq OWNED BY public.curriculum_logs.id;
CREATE TABLE public.invites (
    id integer NOT NULL,
    token character varying NOT NULL,
    created_by_id integer NOT NULL,
    used_by_id integer,
    used_at timestamp without time zone,
    expires_at timestamp without time zone NOT NULL,
    created_at timestamp without time zone NOT NULL
);
CREATE SEQUENCE public.invites_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;
ALTER SEQUENCE public.invites_id_seq OWNED BY public.invites.id;
CREATE TABLE public.lesson_assets (
    id integer NOT NULL,
    lesson_id integer NOT NULL,
    curriculum_id integer NOT NULL,
    kind public.assetkind NOT NULL,
    status public.assetstatus NOT NULL,
    slug character varying NOT NULL,
    path character varying NOT NULL,
    spec jsonb,
    coverage jsonb,
    slide_count integer NOT NULL,
    duration_s double precision NOT NULL,
    bytes integer NOT NULL,
    voice character varying NOT NULL,
    model character varying NOT NULL,
    provider character varying NOT NULL,
    source_version integer NOT NULL,
    error character varying,
    created_at timestamp without time zone NOT NULL,
    updated_at timestamp without time zone NOT NULL
);
CREATE SEQUENCE public.lesson_assets_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;
ALTER SEQUENCE public.lesson_assets_id_seq OWNED BY public.lesson_assets.id;
CREATE TABLE public.lessons (
    id integer NOT NULL,
    curriculum_id integer NOT NULL,
    module_idx integer NOT NULL,
    lesson_idx integer NOT NULL,
    lesson_uid character varying,
    title character varying NOT NULL,
    body text,
    citations jsonb,
    model character varying NOT NULL,
    version integer NOT NULL,
    status public.lessonstatus NOT NULL,
    completed boolean NOT NULL,
    edited boolean NOT NULL,
    last_viewed_at timestamp without time zone,
    created_at timestamp without time zone NOT NULL,
    updated_at timestamp without time zone NOT NULL
);
CREATE SEQUENCE public.lessons_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;
ALTER SEQUENCE public.lessons_id_seq OWNED BY public.lessons.id;
CREATE TABLE public.model_config (
    id integer NOT NULL,
    model_professor character varying NOT NULL,
    model_fast character varying NOT NULL,
    model_embed character varying NOT NULL,
    model_pin character varying,
    updated_at timestamp without time zone NOT NULL,
    provider_professor character varying,
    provider_fast character varying,
    provider_embed character varying,
    bedrock_model_professor character varying NOT NULL,
    bedrock_model_fast character varying NOT NULL,
    bedrock_model_embed character varying NOT NULL,
    provider_speech character varying NOT NULL,
    speech_voice_piper character varying NOT NULL,
    speech_voice_xtts character varying NOT NULL,
    speech_voice_polly character varying NOT NULL,
    polly_engine character varying NOT NULL,
    bedrock_region character varying NOT NULL,
    bedrock_access_key character varying NOT NULL,
    bedrock_secret_key character varying NOT NULL,
    bedrock_extra_professor character varying NOT NULL,
    bedrock_extra_fast character varying NOT NULL,
    bedrock_extra_embed character varying NOT NULL,
    bedrock_max_tokens_professor integer,
    bedrock_max_tokens_fast integer,
    embed_serving_provider character varying NOT NULL,
    embed_serving_model character varying NOT NULL
);
CREATE SEQUENCE public.model_config_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;
ALTER SEQUENCE public.model_config_id_seq OWNED BY public.model_config.id;
CREATE TABLE public.new_user_announcement (
    id integer NOT NULL,
    html_content text,
    is_enabled boolean NOT NULL,
    updated_at timestamp without time zone NOT NULL,
    updated_by_id integer
);
CREATE SEQUENCE public.new_user_announcement_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;
ALTER SEQUENCE public.new_user_announcement_id_seq OWNED BY public.new_user_announcement.id;
CREATE TABLE public.review_cards (
    id integer NOT NULL,
    user_id integer NOT NULL,
    curriculum_id integer NOT NULL,
    objective character varying NOT NULL,
    difficulty double precision NOT NULL,
    stability double precision NOT NULL,
    reps integer NOT NULL,
    lapses integer NOT NULL,
    interval_days integer NOT NULL,
    due timestamp without time zone NOT NULL,
    last_review timestamp without time zone,
    last_item jsonb,
    total_reviews integer NOT NULL,
    total_correct integer NOT NULL,
    created_at timestamp without time zone NOT NULL,
    updated_at timestamp without time zone NOT NULL
);
CREATE SEQUENCE public.review_cards_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;
ALTER SEQUENCE public.review_cards_id_seq OWNED BY public.review_cards.id;
CREATE TABLE public.security_settings (
    id integer NOT NULL,
    mfa_enforce_admin boolean NOT NULL,
    mfa_enforce_all boolean NOT NULL,
    admin_contact_email character varying NOT NULL,
    updated_at timestamp without time zone NOT NULL,
    updated_by_id integer
);
CREATE SEQUENCE public.security_settings_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;
ALTER SEQUENCE public.security_settings_id_seq OWNED BY public.security_settings.id;
CREATE TABLE public.sessions (
    id integer NOT NULL,
    owner_id integer NOT NULL,
    curriculum_id integer,
    session_type public.sessiontype NOT NULL,
    title character varying NOT NULL,
    messages jsonb,
    notes text,
    created_at timestamp without time zone NOT NULL,
    updated_at timestamp without time zone NOT NULL
);
CREATE SEQUENCE public.sessions_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;
ALTER SEQUENCE public.sessions_id_seq OWNED BY public.sessions.id;
CREATE TABLE public.sources (
    id integer NOT NULL,
    owner_id integer NOT NULL,
    curriculum_id integer,
    origin public.sourceorigin NOT NULL,
    kind public.sourcekind NOT NULL,
    title character varying NOT NULL,
    url character varying,
    file_path character varying,
    bytes integer NOT NULL,
    status public.sourcestatus NOT NULL,
    credibility jsonb,
    error character varying,
    extracted_text text,
    created_at timestamp without time zone NOT NULL,
    updated_at timestamp without time zone NOT NULL
);
CREATE SEQUENCE public.sources_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;
ALTER SEQUENCE public.sources_id_seq OWNED BY public.sources.id;
CREATE TABLE public.users (
    id integer NOT NULL,
    email character varying NOT NULL,
    hashed_password character varying NOT NULL,
    display_name character varying NOT NULL,
    role public.role NOT NULL,
    is_active boolean NOT NULL,
    learning_profile jsonb,
    storage_quota_mb integer,
    ai_budget_week character varying NOT NULL,
    ai_curriculum_builds_limit integer,
    ai_curriculum_builds_used integer NOT NULL,
    ai_slideshow_builds_limit integer,
    ai_slideshow_builds_used integer NOT NULL,
    ai_video_builds_limit integer,
    ai_video_builds_used integer NOT NULL,
    ai_test_generations_limit integer,
    ai_test_generations_used integer NOT NULL,
    ai_professor_turns_limit integer,
    ai_professor_turns_used integer NOT NULL,
    media_pref_voice character varying NOT NULL,
    media_pref_speed double precision,
    media_pref_theme character varying NOT NULL,
    media_pref_theme_overrides jsonb,
    media_pref_detail_level character varying NOT NULL,
    mfa_secret character varying,
    mfa_enabled boolean NOT NULL,
    password_reset_token character varying,
    password_reset_expires_at timestamp without time zone,
    show_new_user_popup boolean NOT NULL,
    banner_dismissed_version integer NOT NULL,
    created_at timestamp without time zone NOT NULL,
    updated_at timestamp without time zone NOT NULL,
    ai_daily_budget integer DEFAULT 300 NOT NULL,
    ai_requests_today integer DEFAULT 0 NOT NULL,
    ai_budget_day character varying DEFAULT ''::character varying NOT NULL
);
CREATE SEQUENCE public.users_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;
ALTER SEQUENCE public.users_id_seq OWNED BY public.users.id;
ALTER TABLE ONLY public.activity_logs ALTER COLUMN id SET DEFAULT nextval('public.activity_logs_id_seq'::regclass);
ALTER TABLE ONLY public.assessments ALTER COLUMN id SET DEFAULT nextval('public.assessments_id_seq'::regclass);
ALTER TABLE ONLY public.backups ALTER COLUMN id SET DEFAULT nextval('public.backups_id_seq'::regclass);
ALTER TABLE ONLY public.banner_announcement ALTER COLUMN id SET DEFAULT nextval('public.banner_announcement_id_seq'::regclass);
ALTER TABLE ONLY public.budget_defaults ALTER COLUMN id SET DEFAULT nextval('public.budget_defaults_id_seq'::regclass);
ALTER TABLE ONLY public.bulletin_items ALTER COLUMN id SET DEFAULT nextval('public.bulletin_items_id_seq'::regclass);
ALTER TABLE ONLY public.curricula ALTER COLUMN id SET DEFAULT nextval('public.curricula_id_seq'::regclass);
ALTER TABLE ONLY public.curriculum_logs ALTER COLUMN id SET DEFAULT nextval('public.curriculum_logs_id_seq'::regclass);
ALTER TABLE ONLY public.invites ALTER COLUMN id SET DEFAULT nextval('public.invites_id_seq'::regclass);
ALTER TABLE ONLY public.lesson_assets ALTER COLUMN id SET DEFAULT nextval('public.lesson_assets_id_seq'::regclass);
ALTER TABLE ONLY public.lessons ALTER COLUMN id SET DEFAULT nextval('public.lessons_id_seq'::regclass);
ALTER TABLE ONLY public.model_config ALTER COLUMN id SET DEFAULT nextval('public.model_config_id_seq'::regclass);
ALTER TABLE ONLY public.new_user_announcement ALTER COLUMN id SET DEFAULT nextval('public.new_user_announcement_id_seq'::regclass);
ALTER TABLE ONLY public.review_cards ALTER COLUMN id SET DEFAULT nextval('public.review_cards_id_seq'::regclass);
ALTER TABLE ONLY public.security_settings ALTER COLUMN id SET DEFAULT nextval('public.security_settings_id_seq'::regclass);
ALTER TABLE ONLY public.sessions ALTER COLUMN id SET DEFAULT nextval('public.sessions_id_seq'::regclass);
ALTER TABLE ONLY public.sources ALTER COLUMN id SET DEFAULT nextval('public.sources_id_seq'::regclass);
ALTER TABLE ONLY public.users ALTER COLUMN id SET DEFAULT nextval('public.users_id_seq'::regclass);
INSERT INTO public.activity_logs VALUES (1, 1, 'login', NULL, NULL, 'fixture', '{}', NULL, '2026-12-22 21:12:14.72565');
INSERT INTO public.curricula VALUES (1, 2, 'Fixture course', 'Testing', '', '{"modules": [{"title": "Module 1: Foundations", "lessons": [{"title": "Lesson 1: What a fixture is", "objectives": ["Explain a fixture"]}, {"title": "Lesson 2: Why adoption matters", "objectives": ["Describe adoption"]}]}]}', 1, 'module', '[]', '[]', 'draft', false, '2026-12-22 21:12:14.715142', '2026-12-22 21:12:14.715159');
INSERT INTO public.lessons VALUES (1, 1, 0, 0, NULL, 'Lesson 1', 'Body text.', '[]', '', 1, 'ready', false, false, NULL, '2026-12-22 21:12:14.726336', '2026-12-22 21:12:14.726349');
INSERT INTO public.lessons VALUES (2, 1, 0, 1, NULL, 'Lesson 2', 'Body text.', '[]', '', 1, 'ready', false, false, NULL, '2026-12-22 21:12:14.726589', '2026-12-22 21:12:14.7266');
INSERT INTO public.model_config VALUES (1, 'qwen3.6:27b', 'qwen3-30b-a3b', 'nomic-embed-text', NULL, '2026-12-22 21:12:14.725777', NULL, NULL, NULL, 'us.anthropic.claude-sonnet-5', 'us.anthropic.claude-haiku-4-5-20251001-v1:0', 'amazon.titan-embed-text-v2:0', 'piper', 'en_GB-alan-medium', '', 'Joanna', 'neural', 'us-east-1', '', '', '', '', '', NULL, NULL, 'ollama', 'nomic-embed-text');
INSERT INTO public.review_cards VALUES (1, 2, 1, 'Explain a fixture', 0, 0, 0, 0, 0, '2026-12-22 21:12:14.726699', NULL, '{}', 0, 0, '2026-12-22 21:12:14.726728', '2026-12-22 21:12:14.726737');
INSERT INTO public.sessions VALUES (1, 2, 1, 'general', 'Chat', '[]', '', '2026-12-22 21:12:14.722421', '2026-12-22 21:12:14.722434');
INSERT INTO public.sources VALUES (1, 2, 1, 'upload', 'txt', 'Notes', NULL, NULL, 0, 'embedded', '{}', NULL, 'Fixture source text.', '2026-12-22 21:12:14.726001', '2026-12-22 21:12:14.726013');
INSERT INTO public.users VALUES (1, 'admin@fixture.test', 'xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx', 'Admin', 'admin', true, '{}', NULL, '', NULL, 0, NULL, 0, NULL, 0, NULL, 0, NULL, 0, '', NULL, '', '{}', '', NULL, false, NULL, NULL, true, 0, '2026-12-22 21:12:14.68935', '2026-12-22 21:12:14.689365', 300, 0, '');
INSERT INTO public.users VALUES (2, 'learner@fixture.test', 'yyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyy', 'Lea', 'user', true, '{}', NULL, '', NULL, 0, NULL, 0, NULL, 0, NULL, 0, NULL, 0, '', NULL, '', '{}', '', NULL, false, NULL, NULL, true, 0, '2026-12-22 21:12:14.689652', '2026-12-22 21:12:14.689665', 300, 0, '');
SELECT pg_catalog.setval('public.activity_logs_id_seq', 1, true);
SELECT pg_catalog.setval('public.assessments_id_seq', 1, false);
SELECT pg_catalog.setval('public.backups_id_seq', 1, false);
SELECT pg_catalog.setval('public.banner_announcement_id_seq', 1, false);
SELECT pg_catalog.setval('public.budget_defaults_id_seq', 1, false);
SELECT pg_catalog.setval('public.bulletin_items_id_seq', 1, false);
SELECT pg_catalog.setval('public.curricula_id_seq', 1, true);
SELECT pg_catalog.setval('public.curriculum_logs_id_seq', 1, false);
SELECT pg_catalog.setval('public.invites_id_seq', 1, false);
SELECT pg_catalog.setval('public.lesson_assets_id_seq', 1, false);
SELECT pg_catalog.setval('public.lessons_id_seq', 2, true);
SELECT pg_catalog.setval('public.model_config_id_seq', 1, true);
SELECT pg_catalog.setval('public.new_user_announcement_id_seq', 1, false);
SELECT pg_catalog.setval('public.review_cards_id_seq', 1, true);
SELECT pg_catalog.setval('public.security_settings_id_seq', 1, false);
SELECT pg_catalog.setval('public.sessions_id_seq', 1, true);
SELECT pg_catalog.setval('public.sources_id_seq', 1, true);
SELECT pg_catalog.setval('public.users_id_seq', 2, true);
ALTER TABLE ONLY public.activity_logs
    ADD CONSTRAINT activity_logs_pkey PRIMARY KEY (id);
ALTER TABLE ONLY public.assessments
    ADD CONSTRAINT assessments_pkey PRIMARY KEY (id);
ALTER TABLE ONLY public.backups
    ADD CONSTRAINT backups_pkey PRIMARY KEY (id);
ALTER TABLE ONLY public.banner_announcement
    ADD CONSTRAINT banner_announcement_pkey PRIMARY KEY (id);
ALTER TABLE ONLY public.budget_defaults
    ADD CONSTRAINT budget_defaults_pkey PRIMARY KEY (id);
ALTER TABLE ONLY public.bulletin_items
    ADD CONSTRAINT bulletin_items_pkey PRIMARY KEY (id);
ALTER TABLE ONLY public.curricula
    ADD CONSTRAINT curricula_pkey PRIMARY KEY (id);
ALTER TABLE ONLY public.curriculum_logs
    ADD CONSTRAINT curriculum_logs_pkey PRIMARY KEY (id);
ALTER TABLE ONLY public.invites
    ADD CONSTRAINT invites_pkey PRIMARY KEY (id);
ALTER TABLE ONLY public.lesson_assets
    ADD CONSTRAINT lesson_assets_pkey PRIMARY KEY (id);
ALTER TABLE ONLY public.lessons
    ADD CONSTRAINT lessons_pkey PRIMARY KEY (id);
ALTER TABLE ONLY public.model_config
    ADD CONSTRAINT model_config_pkey PRIMARY KEY (id);
ALTER TABLE ONLY public.new_user_announcement
    ADD CONSTRAINT new_user_announcement_pkey PRIMARY KEY (id);
ALTER TABLE ONLY public.review_cards
    ADD CONSTRAINT review_cards_pkey PRIMARY KEY (id);
ALTER TABLE ONLY public.security_settings
    ADD CONSTRAINT security_settings_pkey PRIMARY KEY (id);
ALTER TABLE ONLY public.sessions
    ADD CONSTRAINT sessions_pkey PRIMARY KEY (id);
ALTER TABLE ONLY public.sources
    ADD CONSTRAINT sources_pkey PRIMARY KEY (id);
ALTER TABLE ONLY public.lesson_assets
    ADD CONSTRAINT uq_lesson_asset_kind UNIQUE (lesson_id, kind);
ALTER TABLE ONLY public.users
    ADD CONSTRAINT users_pkey PRIMARY KEY (id);
CREATE INDEX ix_activity_logs_action ON public.activity_logs USING btree (action);
CREATE INDEX ix_activity_logs_created_at ON public.activity_logs USING btree (created_at);
CREATE INDEX ix_activity_logs_user_id ON public.activity_logs USING btree (user_id);
CREATE INDEX ix_assessments_curriculum_id ON public.assessments USING btree (curriculum_id);
CREATE INDEX ix_assessments_owner_id ON public.assessments USING btree (owner_id);
CREATE INDEX ix_assessments_parent_id ON public.assessments USING btree (parent_id);
CREATE INDEX ix_backups_owner_id ON public.backups USING btree (owner_id);
CREATE INDEX ix_bulletin_items_curriculum_id ON public.bulletin_items USING btree (curriculum_id);
CREATE INDEX ix_bulletin_items_publisher_id ON public.bulletin_items USING btree (publisher_id);
CREATE INDEX ix_curricula_owner_id ON public.curricula USING btree (owner_id);
CREATE INDEX ix_curriculum_logs_curriculum_id ON public.curriculum_logs USING btree (curriculum_id);
CREATE INDEX ix_curriculum_logs_operation ON public.curriculum_logs USING btree (operation);
CREATE INDEX ix_curriculum_logs_started_at ON public.curriculum_logs USING btree (started_at);
CREATE INDEX ix_curriculum_logs_status ON public.curriculum_logs USING btree (status);
CREATE INDEX ix_curriculum_logs_user_id ON public.curriculum_logs USING btree (user_id);
CREATE INDEX ix_invites_created_by_id ON public.invites USING btree (created_by_id);
CREATE UNIQUE INDEX ix_invites_token ON public.invites USING btree (token);
CREATE INDEX ix_lesson_assets_curriculum_id ON public.lesson_assets USING btree (curriculum_id);
CREATE INDEX ix_lesson_assets_lesson_id ON public.lesson_assets USING btree (lesson_id);
CREATE INDEX ix_lesson_assets_slug ON public.lesson_assets USING btree (slug);
CREATE INDEX ix_lessons_curriculum_id ON public.lessons USING btree (curriculum_id);
CREATE INDEX ix_lessons_lesson_uid ON public.lessons USING btree (lesson_uid);
CREATE INDEX ix_review_cards_curriculum_id ON public.review_cards USING btree (curriculum_id);
CREATE INDEX ix_review_cards_user_id ON public.review_cards USING btree (user_id);
CREATE INDEX ix_sessions_curriculum_id ON public.sessions USING btree (curriculum_id);
CREATE INDEX ix_sessions_owner_id ON public.sessions USING btree (owner_id);
CREATE INDEX ix_sessions_session_type ON public.sessions USING btree (session_type);
CREATE INDEX ix_sources_curriculum_id ON public.sources USING btree (curriculum_id);
CREATE INDEX ix_sources_owner_id ON public.sources USING btree (owner_id);
CREATE UNIQUE INDEX ix_users_email ON public.users USING btree (email);
ALTER TABLE ONLY public.activity_logs
    ADD CONSTRAINT activity_logs_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.users(id);
ALTER TABLE ONLY public.assessments
    ADD CONSTRAINT assessments_curriculum_id_fkey FOREIGN KEY (curriculum_id) REFERENCES public.curricula(id) ON DELETE CASCADE;
ALTER TABLE ONLY public.assessments
    ADD CONSTRAINT assessments_owner_id_fkey FOREIGN KEY (owner_id) REFERENCES public.users(id);
ALTER TABLE ONLY public.assessments
    ADD CONSTRAINT assessments_parent_id_fkey FOREIGN KEY (parent_id) REFERENCES public.assessments(id);
ALTER TABLE ONLY public.backups
    ADD CONSTRAINT backups_owner_id_fkey FOREIGN KEY (owner_id) REFERENCES public.users(id);
ALTER TABLE ONLY public.banner_announcement
    ADD CONSTRAINT banner_announcement_updated_by_id_fkey FOREIGN KEY (updated_by_id) REFERENCES public.users(id);
ALTER TABLE ONLY public.bulletin_items
    ADD CONSTRAINT bulletin_items_curriculum_id_fkey FOREIGN KEY (curriculum_id) REFERENCES public.curricula(id) ON DELETE CASCADE;
ALTER TABLE ONLY public.bulletin_items
    ADD CONSTRAINT bulletin_items_publisher_id_fkey FOREIGN KEY (publisher_id) REFERENCES public.users(id);
ALTER TABLE ONLY public.curricula
    ADD CONSTRAINT curricula_owner_id_fkey FOREIGN KEY (owner_id) REFERENCES public.users(id);
ALTER TABLE ONLY public.curriculum_logs
    ADD CONSTRAINT curriculum_logs_curriculum_id_fkey FOREIGN KEY (curriculum_id) REFERENCES public.curricula(id) ON DELETE CASCADE;
ALTER TABLE ONLY public.curriculum_logs
    ADD CONSTRAINT curriculum_logs_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.users(id);
ALTER TABLE ONLY public.invites
    ADD CONSTRAINT invites_created_by_id_fkey FOREIGN KEY (created_by_id) REFERENCES public.users(id);
ALTER TABLE ONLY public.invites
    ADD CONSTRAINT invites_used_by_id_fkey FOREIGN KEY (used_by_id) REFERENCES public.users(id);
ALTER TABLE ONLY public.lesson_assets
    ADD CONSTRAINT lesson_assets_curriculum_id_fkey FOREIGN KEY (curriculum_id) REFERENCES public.curricula(id) ON DELETE CASCADE;
ALTER TABLE ONLY public.lesson_assets
    ADD CONSTRAINT lesson_assets_lesson_id_fkey FOREIGN KEY (lesson_id) REFERENCES public.lessons(id) ON DELETE CASCADE;
ALTER TABLE ONLY public.lessons
    ADD CONSTRAINT lessons_curriculum_id_fkey FOREIGN KEY (curriculum_id) REFERENCES public.curricula(id) ON DELETE CASCADE;
ALTER TABLE ONLY public.new_user_announcement
    ADD CONSTRAINT new_user_announcement_updated_by_id_fkey FOREIGN KEY (updated_by_id) REFERENCES public.users(id);
ALTER TABLE ONLY public.review_cards
    ADD CONSTRAINT review_cards_curriculum_id_fkey FOREIGN KEY (curriculum_id) REFERENCES public.curricula(id) ON DELETE CASCADE;
ALTER TABLE ONLY public.review_cards
    ADD CONSTRAINT review_cards_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.users(id);
ALTER TABLE ONLY public.security_settings
    ADD CONSTRAINT security_settings_updated_by_id_fkey FOREIGN KEY (updated_by_id) REFERENCES public.users(id);
ALTER TABLE ONLY public.sessions
    ADD CONSTRAINT sessions_curriculum_id_fkey FOREIGN KEY (curriculum_id) REFERENCES public.curricula(id) ON DELETE CASCADE;
ALTER TABLE ONLY public.sessions
    ADD CONSTRAINT sessions_owner_id_fkey FOREIGN KEY (owner_id) REFERENCES public.users(id);
ALTER TABLE ONLY public.sources
    ADD CONSTRAINT sources_curriculum_id_fkey FOREIGN KEY (curriculum_id) REFERENCES public.curricula(id) ON DELETE CASCADE;
ALTER TABLE ONLY public.sources
    ADD CONSTRAINT sources_owner_id_fkey FOREIGN KEY (owner_id) REFERENCES public.users(id);
