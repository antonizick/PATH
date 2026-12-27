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
    'essay',
    'coding'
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
CREATE TABLE public.lessons (
    id integer NOT NULL,
    curriculum_id integer NOT NULL,
    module_idx integer NOT NULL,
    lesson_idx integer NOT NULL,
    title character varying NOT NULL,
    body text,
    citations jsonb,
    model character varying NOT NULL,
    version integer NOT NULL,
    status public.lessonstatus NOT NULL,
    completed boolean NOT NULL,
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
    updated_at timestamp without time zone NOT NULL
);
CREATE SEQUENCE public.model_config_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;
ALTER SEQUENCE public.model_config_id_seq OWNED BY public.model_config.id;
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
    storage_quota_mb integer NOT NULL,
    mfa_secret character varying,
    mfa_enabled boolean NOT NULL,
    password_reset_token character varying,
    password_reset_expires_at timestamp without time zone,
    created_at timestamp without time zone NOT NULL,
    updated_at timestamp without time zone NOT NULL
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
ALTER TABLE ONLY public.bulletin_items ALTER COLUMN id SET DEFAULT nextval('public.bulletin_items_id_seq'::regclass);
ALTER TABLE ONLY public.curricula ALTER COLUMN id SET DEFAULT nextval('public.curricula_id_seq'::regclass);
ALTER TABLE ONLY public.lessons ALTER COLUMN id SET DEFAULT nextval('public.lessons_id_seq'::regclass);
ALTER TABLE ONLY public.model_config ALTER COLUMN id SET DEFAULT nextval('public.model_config_id_seq'::regclass);
ALTER TABLE ONLY public.sessions ALTER COLUMN id SET DEFAULT nextval('public.sessions_id_seq'::regclass);
ALTER TABLE ONLY public.sources ALTER COLUMN id SET DEFAULT nextval('public.sources_id_seq'::regclass);
ALTER TABLE ONLY public.users ALTER COLUMN id SET DEFAULT nextval('public.users_id_seq'::regclass);
INSERT INTO public.activity_logs VALUES (1, 1, 'login', NULL, NULL, 'fixture', '{}', NULL, '2026-12-22 21:12:12.96138');
INSERT INTO public.curricula VALUES (1, 2, 'Fixture course', 'Testing', '', '{"modules": [{"title": "Module 1: Foundations", "lessons": [{"title": "Lesson 1: What a fixture is", "objectives": ["Explain a fixture"]}, {"title": "Lesson 2: Why adoption matters", "objectives": ["Describe adoption"]}]}]}', 1, 'module', '[]', '[]', 'draft', false, '2026-12-22 21:12:12.95093', '2026-12-22 21:12:12.950941');
INSERT INTO public.lessons VALUES (1, 1, 0, 0, 'Lesson 1', 'Body text.', '[]', '', 1, 'ready', false, NULL, '2026-12-22 21:12:12.961874', '2026-12-22 21:12:12.961884');
INSERT INTO public.lessons VALUES (2, 1, 0, 1, 'Lesson 2', 'Body text.', '[]', '', 1, 'ready', false, NULL, '2026-12-22 21:12:12.962111', '2026-12-22 21:12:12.96212');
INSERT INTO public.model_config VALUES (1, 'qwen3.6:27b', 'qwen3.5:latest', 'nomic-embed-text', NULL, '2026-12-22 21:12:12.961497');
INSERT INTO public.sessions VALUES (1, 2, 1, 'general', 'Chat', '[]', '', '2026-12-22 21:12:12.958401', '2026-12-22 21:12:12.958412');
INSERT INTO public.sources VALUES (1, 2, 1, 'upload', 'txt', 'Notes', NULL, NULL, 0, 'embedded', '{}', NULL, 'Fixture source text.', '2026-12-22 21:12:12.961612', '2026-12-22 21:12:12.961621');
INSERT INTO public.users VALUES (1, 'admin@fixture.test', 'xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx', 'Admin', 'admin', true, '{}', 1024, NULL, false, NULL, NULL, '2026-12-22 21:12:12.927041', '2026-12-22 21:12:12.927054');
INSERT INTO public.users VALUES (2, 'learner@fixture.test', 'yyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyy', 'Lea', 'user', true, '{}', 1024, NULL, false, NULL, NULL, '2026-12-22 21:12:12.927246', '2026-12-22 21:12:12.927259');
SELECT pg_catalog.setval('public.activity_logs_id_seq', 1, true);
SELECT pg_catalog.setval('public.assessments_id_seq', 1, false);
SELECT pg_catalog.setval('public.backups_id_seq', 1, false);
SELECT pg_catalog.setval('public.bulletin_items_id_seq', 1, false);
SELECT pg_catalog.setval('public.curricula_id_seq', 1, true);
SELECT pg_catalog.setval('public.lessons_id_seq', 2, true);
SELECT pg_catalog.setval('public.model_config_id_seq', 1, true);
SELECT pg_catalog.setval('public.sessions_id_seq', 1, true);
SELECT pg_catalog.setval('public.sources_id_seq', 1, true);
SELECT pg_catalog.setval('public.users_id_seq', 2, true);
ALTER TABLE ONLY public.activity_logs
    ADD CONSTRAINT activity_logs_pkey PRIMARY KEY (id);
ALTER TABLE ONLY public.assessments
    ADD CONSTRAINT assessments_pkey PRIMARY KEY (id);
ALTER TABLE ONLY public.backups
    ADD CONSTRAINT backups_pkey PRIMARY KEY (id);
ALTER TABLE ONLY public.bulletin_items
    ADD CONSTRAINT bulletin_items_pkey PRIMARY KEY (id);
ALTER TABLE ONLY public.curricula
    ADD CONSTRAINT curricula_pkey PRIMARY KEY (id);
ALTER TABLE ONLY public.lessons
    ADD CONSTRAINT lessons_pkey PRIMARY KEY (id);
ALTER TABLE ONLY public.model_config
    ADD CONSTRAINT model_config_pkey PRIMARY KEY (id);
ALTER TABLE ONLY public.sessions
    ADD CONSTRAINT sessions_pkey PRIMARY KEY (id);
ALTER TABLE ONLY public.sources
    ADD CONSTRAINT sources_pkey PRIMARY KEY (id);
ALTER TABLE ONLY public.users
    ADD CONSTRAINT users_pkey PRIMARY KEY (id);
CREATE INDEX ix_activity_logs_action ON public.activity_logs USING btree (action);
CREATE INDEX ix_activity_logs_created_at ON public.activity_logs USING btree (created_at);
CREATE INDEX ix_activity_logs_user_id ON public.activity_logs USING btree (user_id);
CREATE INDEX ix_assessments_curriculum_id ON public.assessments USING btree (curriculum_id);
CREATE INDEX ix_assessments_owner_id ON public.assessments USING btree (owner_id);
CREATE INDEX ix_backups_owner_id ON public.backups USING btree (owner_id);
CREATE INDEX ix_bulletin_items_curriculum_id ON public.bulletin_items USING btree (curriculum_id);
CREATE INDEX ix_bulletin_items_publisher_id ON public.bulletin_items USING btree (publisher_id);
CREATE INDEX ix_curricula_owner_id ON public.curricula USING btree (owner_id);
CREATE INDEX ix_lessons_curriculum_id ON public.lessons USING btree (curriculum_id);
CREATE INDEX ix_sessions_curriculum_id ON public.sessions USING btree (curriculum_id);
CREATE INDEX ix_sessions_owner_id ON public.sessions USING btree (owner_id);
CREATE INDEX ix_sessions_session_type ON public.sessions USING btree (session_type);
CREATE INDEX ix_sources_curriculum_id ON public.sources USING btree (curriculum_id);
CREATE INDEX ix_sources_owner_id ON public.sources USING btree (owner_id);
CREATE UNIQUE INDEX ix_users_email ON public.users USING btree (email);
ALTER TABLE ONLY public.activity_logs
    ADD CONSTRAINT activity_logs_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.users(id);
ALTER TABLE ONLY public.assessments
    ADD CONSTRAINT assessments_curriculum_id_fkey FOREIGN KEY (curriculum_id) REFERENCES public.curricula(id);
ALTER TABLE ONLY public.assessments
    ADD CONSTRAINT assessments_owner_id_fkey FOREIGN KEY (owner_id) REFERENCES public.users(id);
ALTER TABLE ONLY public.backups
    ADD CONSTRAINT backups_owner_id_fkey FOREIGN KEY (owner_id) REFERENCES public.users(id);
ALTER TABLE ONLY public.bulletin_items
    ADD CONSTRAINT bulletin_items_curriculum_id_fkey FOREIGN KEY (curriculum_id) REFERENCES public.curricula(id);
ALTER TABLE ONLY public.bulletin_items
    ADD CONSTRAINT bulletin_items_publisher_id_fkey FOREIGN KEY (publisher_id) REFERENCES public.users(id);
ALTER TABLE ONLY public.curricula
    ADD CONSTRAINT curricula_owner_id_fkey FOREIGN KEY (owner_id) REFERENCES public.users(id);
ALTER TABLE ONLY public.lessons
    ADD CONSTRAINT lessons_curriculum_id_fkey FOREIGN KEY (curriculum_id) REFERENCES public.curricula(id);
ALTER TABLE ONLY public.sessions
    ADD CONSTRAINT sessions_curriculum_id_fkey FOREIGN KEY (curriculum_id) REFERENCES public.curricula(id);
ALTER TABLE ONLY public.sessions
    ADD CONSTRAINT sessions_owner_id_fkey FOREIGN KEY (owner_id) REFERENCES public.users(id);
ALTER TABLE ONLY public.sources
    ADD CONSTRAINT sources_curriculum_id_fkey FOREIGN KEY (curriculum_id) REFERENCES public.curricula(id);
ALTER TABLE ONLY public.sources
    ADD CONSTRAINT sources_owner_id_fkey FOREIGN KEY (owner_id) REFERENCES public.users(id);
