-- ITTO Pipeline DB Schema
-- Supabase (PostgreSQL) 용. scripts/setup_db.py로 실행.
-- gen_random_uuid() 사용을 위해 pgcrypto 필요.

create extension if not exists pgcrypto;

-- 1. x_posts
create table if not exists x_posts (
    id uuid primary key default gen_random_uuid(),
    post_id text unique not null,
    author text,
    content text,
    likes int default 0,
    retweets int default 0,
    replies int default 0,
    url text,
    posted_at timestamptz,
    keyword text,
    lang text,
    created_at timestamptz default now()
);
create index if not exists idx_x_posts_keyword_posted on x_posts(keyword, posted_at desc);

-- 2. instagram_posts
create table if not exists instagram_posts (
    id uuid primary key default gen_random_uuid(),
    post_id text unique not null,
    author text,
    caption text,
    likes int default 0,
    comments int default 0,
    url text,
    media_type text,
    posted_at timestamptz,
    keyword text,
    created_at timestamptz default now()
);

-- 3. news_articles
create table if not exists news_articles (
    id uuid primary key default gen_random_uuid(),
    url text unique not null,
    source text,
    title text,
    summary text,
    published_at timestamptz,
    keyword text,
    created_at timestamptz default now()
);

-- 4. yahoo_qa
create table if not exists yahoo_qa (
    id uuid primary key default gen_random_uuid(),
    question_id text unique not null,
    question text,
    answer text,
    category text,
    answer_count int default 0,
    url text,
    posted_at timestamptz,
    keyword text,
    created_at timestamptz default now()
);

-- 5. youtube_videos
create table if not exists youtube_videos (
    id uuid primary key default gen_random_uuid(),
    video_id text unique not null,
    channel_id text,
    title text,
    description text,
    views bigint default 0,
    likes int default 0,
    comments int default 0,
    published_at timestamptz,
    keyword text,
    created_at timestamptz default now()
);

-- 6. trends
create table if not exists trends (
    id uuid primary key default gen_random_uuid(),
    keyword text not null,
    region text default 'JP',
    score int,
    related jsonb,
    collected_at timestamptz default now(),
    collected_date date not null default current_date,
    unique (keyword, collected_date)
);
create index if not exists idx_trends_collected on trends(collected_at desc);

-- 7. competitor_posts
create table if not exists competitor_posts (
    id uuid primary key default gen_random_uuid(),
    platform text not null,
    competitor_handle text,
    post_id text not null,
    content text,
    engagement jsonb,
    posted_at timestamptz,
    created_at timestamptz default now(),
    unique (platform, post_id)
);

-- 8. analysis_results
create table if not exists analysis_results (
    id uuid primary key default gen_random_uuid(),
    run_id uuid,
    source_table text,
    insights jsonb,
    trending_topics jsonb,
    sentiment jsonb,
    created_at timestamptz default now()
);

-- 9. content_drafts
create table if not exists content_drafts (
    draft_id uuid primary key default gen_random_uuid(),
    platform text check (platform in ('x', 'instagram')),
    headline text,
    body text,
    hashtags text[],
    cta text,
    source_analysis_id uuid,
    status text default 'pending',
    notion_page_id text,
    created_at timestamptz default now()
);

-- 10. collection_logs
create table if not exists collection_logs (
    id uuid primary key default gen_random_uuid(),
    collector text not null,
    status text not null,
    records_saved int default 0,
    records_skipped int default 0,
    error_message text,
    started_at timestamptz,
    ended_at timestamptz,
    duration_sec int,
    created_at timestamptz default now()
);
create index if not exists idx_collection_logs_collector on collection_logs(collector, started_at desc);

-- 11. admin_keywords
create table if not exists admin_keywords (
    id serial primary key,
    group_name text not null,
    keyword text not null,
    is_active bool default true,
    priority int default 0,
    created_at timestamptz default now(),
    unique (group_name, keyword)
);

-- 12. youtube_api_keys
create table if not exists youtube_api_keys (
    id serial primary key,
    label text not null,
    encrypted_key text not null,
    is_active bool default true,
    used_today int default 0,
    daily_quota int default 10000,
    last_reset_at timestamptz default now(),
    last_error text,
    key_version int default 1,
    created_at timestamptz default now()
);
create index if not exists idx_youtube_keys_active on youtube_api_keys(is_active, used_today);

-- 13. tiktok_posts
create table if not exists tiktok_posts (
    id uuid primary key default gen_random_uuid(),
    video_id text unique not null,
    author text,
    caption text,
    views bigint default 0,
    likes int default 0,
    comments_count int default 0,
    shares int default 0,
    url text,
    posted_at timestamptz,
    keyword text,
    created_at timestamptz default now()
);
create index if not exists idx_tiktok_posts_keyword_posted on tiktok_posts(keyword, posted_at desc);

-- 14. admin_login_attempts (DB-based rate-limit)
create table if not exists admin_login_attempts (
    ip text primary key,
    attempts int default 0,
    window_started_at timestamptz default now(),
    last_attempt_at timestamptz default now()
);

-- Seed: anchor keyword (pytrends canary)
insert into admin_keywords (group_name, keyword, priority)
values ('anchor', '韓国人彼氏', 100)
on conflict (group_name, keyword) do nothing;

-- Seed: korean_lifestyle keywords
insert into admin_keywords (group_name, keyword, priority) values
('korean_lifestyle', '韓国グルメ', 90),
('korean_lifestyle', '韓国コスメ', 90),
('korean_lifestyle', '韓国ファッション', 85),
('korean_lifestyle', '韓流ドラマ', 85),
('korean_lifestyle', 'K-POP', 80),
('korean_lifestyle', '韓国人彼氏', 100)
on conflict (group_name, keyword) do nothing;

-- Seed: tiktok_hashtags keywords (TikTok ハッシュタグ専用; # prefix 付き)
insert into admin_keywords (group_name, keyword, priority) values
('tiktok_hashtags', '#韓国コスメ', 95),
('tiktok_hashtags', '#韓国ファッション', 90),
('tiktok_hashtags', '#韓国好きな人と繋がりたい', 85),
('tiktok_hashtags', '#韓国ライフスタイル', 85),
('tiktok_hashtags', '#韓国カップル', 90),
('tiktok_hashtags', '#韓国好き', 80),
('tiktok_hashtags', '#オルチャン', 80),
('tiktok_hashtags', '#韓国旅行', 75),
('tiktok_hashtags', '#推し活', 70),
('tiktok_hashtags', '#한일커플', 95)
on conflict (group_name, keyword) do nothing;

-- Seed: japan_female keywords
insert into admin_keywords (group_name, keyword, priority) values
('japan_female', '恋愛', 80),
('japan_female', '片思い', 75),
('japan_female', '結婚', 70),
('japan_female', '婚活', 70),
('japan_female', '可愛い', 65),
('japan_female', 'ダイエット', 65),
('japan_female', '美容', 60)
on conflict (group_name, keyword) do nothing;
