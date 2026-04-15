# ITTO Content Data Collection Pipeline — Implementation Spec (POC)

## 0. Overview

### Purpose
Build an automated pipeline that collects raw data from multiple sources and loads it into a database, to be used for generating Japanese-women-targeted SNS content (X, Instagram).
Collected data will later be analyzed by Claude API to generate trend reports and content drafts.

### POC Duration
Run for 1–2 weeks → validate data volume and quality → decide whether to adjust batch intervals.

---

## 1. Tech Stack

| Layer | Technology | Notes |
|---|---|---|
| Language | Python 3.11+ | |
| Database | Supabase (PostgreSQL) | Managed, free tier 500MB |
| Scheduler | cron (Linux) | Runs on VPS |
| Server | Hetzner CX22 VPS | Ubuntu 22.04 |
| X/Instagram scraping | Apify API | Calls external Actors |
| YouTube | YouTube Data API v3 | Multiple API keys with rotation |
| Google Trends | pytrends library | |
| RSS parsing | feedparser library | |
| Yahoo Chiebukuro | requests + BeautifulSoup | Direct crawling |
| Admin page | FastAPI + Jinja2 | Keyword/config/API key management UI |
| Alert system | Slack Incoming Webhooks | Batch failure and quota alerts |
| Notion output | Notion API | Connected in Phase 5 |
| Analysis/drafts | Claude API (claude-sonnet-4-20250514) | Connected in Phase 5 |

---

## 2. Project Directory Structure

```
itto-pipeline/
├── .env                          # API keys and environment variables (excluded from git)
├── .gitignore
├── requirements.txt
├── config.py                     # Load env vars and define constants
├── db/
│   ├── __init__.py
│   ├── client.py                 # Supabase client singleton
│   └── schema.sql                # Table creation DDL
├── collectors/
│   ├── __init__.py
│   ├── base_collector.py         # Shared logic: dedup check, error handling, logging, alerts
│   ├── rss_collector.py          # RSS news collection
│   ├── trends_collector.py       # Google Trends collection
│   ├── yahoo_collector.py        # Yahoo Chiebukuro Q&A collection
│   ├── youtube_collector.py      # YouTube videos + comments (multi-key rotation)
│   ├── x_collector.py            # X (Twitter) via Apify
│   ├── instagram_collector.py    # Instagram via Apify
│   └── competitor_collector.py   # Competitor account monitoring
├── analyzer/
│   ├── __init__.py
│   └── claude_analyzer.py        # Claude API: trend analysis + draft generation (Phase 5)
├── admin/
│   ├── __init__.py
│   ├── main.py                   # FastAPI app entry point
│   ├── auth.py                   # Basic auth middleware
│   ├── routes/
│   │   ├── keywords.py           # CRUD for all keyword lists
│   │   ├── api_keys.py           # YouTube API key pool management
│   │   └── logs.py               # Collection log viewer
│   └── templates/
│       ├── base.html
│       ├── keywords.html
│       ├── api_keys.html
│       └── logs.html
├── alerts/
│   ├── __init__.py
│   └── slack.py                  # Slack Incoming Webhook alert sender
├── scheduler/
│   └── crontab                   # Cron config file
├── logs/                         # Collector log output directory
└── scripts/
    ├── setup_db.py               # DB schema initialization script
    ├── health_check.py           # Run each collector individually for sanity check
    └── reset_youtube_quotas.py   # Reset used_today=0 and is_active=TRUE for all YouTube API keys
```

---

## 3. Environment Variables (.env)

```env
# Supabase
SUPABASE_URL=https://xxxx.supabase.co
SUPABASE_KEY=your_service_role_key

# Apify
APIFY_API_TOKEN=your_apify_token

# YouTube Data API — primary key (additional keys managed via Admin page DB)
YOUTUBE_API_KEY=your_youtube_api_key_1

# Claude API (used in Phase 5)
ANTHROPIC_API_KEY=your_anthropic_key

# Notion API (used in Phase 5)
NOTION_API_KEY=your_notion_key
NOTION_DATABASE_ID=your_notion_db_id

# Admin page
ADMIN_USERNAME=your_admin_username
ADMIN_PASSWORD=your_admin_password         # hashed with bcrypt before use
ADMIN_SECRET_KEY=your_session_secret_key   # random 32-char string — for session signing ONLY

# YouTube API key encryption (separate from session key — rotating one must not affect the other)
# Generate with: python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
YOUTUBE_KEY_ENCRYPTION_KEY=your_fernet_key # Fernet key (44-char base64 string)

# Slack alerts
SLACK_WEBHOOK_URL=https://hooks.slack.com/services/xxx/yyy/zzz
SLACK_ALERT_CHANNEL=#itto-pipeline-alerts  # informational only, set in Slack webhook config

# Logging
LOG_LEVEL=INFO
```

---

## 4. Database Schema (schema.sql)

> Applied to Supabase by running `scripts/setup_db.py`

```sql
-- X posts
CREATE TABLE IF NOT EXISTS x_posts (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    collected_at    TIMESTAMPTZ DEFAULT NOW(),
    post_id         TEXT UNIQUE NOT NULL,
    content         TEXT,
    author_id       TEXT,
    hashtags        TEXT[],
    likes           INTEGER DEFAULT 0,
    retweets        INTEGER DEFAULT 0,
    replies         INTEGER DEFAULT 0,
    posted_at       TIMESTAMPTZ,
    search_keyword  TEXT,
    category_hint   TEXT
);

-- Instagram posts
CREATE TABLE IF NOT EXISTS instagram_posts (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    collected_at    TIMESTAMPTZ DEFAULT NOW(),
    post_id         TEXT UNIQUE NOT NULL,
    caption         TEXT,
    hashtags        TEXT[],
    likes           INTEGER DEFAULT 0,
    comments        INTEGER DEFAULT 0,
    post_type       TEXT,           -- GraphImage / GraphSidecar / GraphVideo
    posted_at       TIMESTAMPTZ,
    search_keyword  TEXT,
    category_hint   TEXT
);

-- RSS news articles
CREATE TABLE IF NOT EXISTS news_articles (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    collected_at    TIMESTAMPTZ DEFAULT NOW(),
    url             TEXT UNIQUE NOT NULL,
    title           TEXT,
    summary         TEXT,
    source          TEXT,           -- e.g. NHK, cancam, with_online
    published_at    TIMESTAMPTZ,
    matched_keyword TEXT
);

-- Yahoo Chiebukuro Q&A
CREATE TABLE IF NOT EXISTS yahoo_qa (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    collected_at    TIMESTAMPTZ DEFAULT NOW(),
    url             TEXT UNIQUE NOT NULL,
    question        TEXT,
    best_answer     TEXT,
    answer_count    INTEGER DEFAULT 0,
    resolved        BOOLEAN DEFAULT FALSE,
    posted_at       TIMESTAMPTZ,
    search_keyword  TEXT
);

-- YouTube videos
CREATE TABLE IF NOT EXISTS youtube_videos (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    collected_at    TIMESTAMPTZ DEFAULT NOW(),
    video_id        TEXT UNIQUE NOT NULL,
    title           TEXT,
    view_count      INTEGER DEFAULT 0,
    like_count      INTEGER DEFAULT 0,
    comment_count   INTEGER DEFAULT 0,
    top_comments    JSONB,          -- top 20 comments as JSON array
    published_at    TIMESTAMPTZ,
    search_keyword  TEXT
);

-- Google Trends
CREATE TABLE IF NOT EXISTS trends (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    collected_at    TIMESTAMPTZ DEFAULT NOW(),
    trend_date      DATE NOT NULL DEFAULT CURRENT_DATE,  -- explicit date for upsert key
    keyword         TEXT NOT NULL,
    interest_score  INTEGER,        -- 0–100
    region          TEXT DEFAULT 'JP',
    period          TEXT DEFAULT 'daily',
    UNIQUE (keyword, trend_date, region, period)         -- required for upsert dedup
);

-- Competitor account posts
CREATE TABLE IF NOT EXISTS competitor_posts (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    collected_at    TIMESTAMPTZ DEFAULT NOW(),
    account_name    TEXT,
    platform        TEXT,           -- x / instagram
    post_id         TEXT UNIQUE NOT NULL,
    content         TEXT,
    likes           INTEGER DEFAULT 0,
    shares          INTEGER DEFAULT 0,
    posted_at       TIMESTAMPTZ
);

-- Claude analysis results (Phase 4)
CREATE TABLE IF NOT EXISTS analysis_results (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    analyzed_at         TIMESTAMPTZ DEFAULT NOW(),
    week_start          DATE UNIQUE,    -- one analysis result per week, enforced
    top_keywords        JSONB,
    engagement_patterns TEXT,
    recommended_topics  JSONB,
    avoid_topics        TEXT,
    raw_output          TEXT
);

-- Content drafts (Phase 4)
CREATE TABLE IF NOT EXISTS content_drafts (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    created_at          TIMESTAMPTZ DEFAULT NOW(),
    channel             TEXT,           -- x / instagram
    category            INTEGER,        -- 1=Core(Japan-Korea matching) 2=Korea Life Practical 3=Korea Life Emotional 4=Bridge(meeting/relationships)
    draft_text          TEXT,
    visual_direction    TEXT,
    based_on_analysis   UUID REFERENCES analysis_results(id),
    status              TEXT DEFAULT 'draft'  -- draft / reviewed / published
);

-- Collection run logs
CREATE TABLE IF NOT EXISTS collection_logs (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    run_at          TIMESTAMPTZ DEFAULT NOW(),
    collector       TEXT NOT NULL,
    status          TEXT NOT NULL,      -- success / partial / failed
    records_saved   INTEGER DEFAULT 0,
    records_skipped INTEGER DEFAULT 0,
    error_message   TEXT
);

-- Admin-managed keyword configuration
-- All keyword lists are stored here and loaded at runtime instead of hardcoded config.py
CREATE TABLE IF NOT EXISTS admin_keywords (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    updated_at      TIMESTAMPTZ DEFAULT NOW(),
    keyword_group   TEXT NOT NULL,      -- x_core / x_life_practical / x_life_emotional /
                                        -- x_bridge / instagram / yahoo / youtube / trends
    keyword_value   TEXT NOT NULL,      -- actual search string (in Japanese)
    label_en        TEXT,               -- English label for admin UI display
    is_active       BOOLEAN DEFAULT TRUE,
    UNIQUE (keyword_group, keyword_value)
);

-- Performance indexes
-- Add after all CREATE TABLE statements
CREATE INDEX IF NOT EXISTS idx_x_posts_collected_at          ON x_posts (collected_at);
CREATE INDEX IF NOT EXISTS idx_instagram_posts_collected_at  ON instagram_posts (collected_at);
CREATE INDEX IF NOT EXISTS idx_youtube_videos_collected_at   ON youtube_videos (collected_at);
CREATE INDEX IF NOT EXISTS idx_news_articles_collected_at    ON news_articles (collected_at);
CREATE INDEX IF NOT EXISTS idx_yahoo_qa_collected_at         ON yahoo_qa (collected_at);
CREATE INDEX IF NOT EXISTS idx_trends_keyword_date           ON trends (keyword, trend_date);
CREATE INDEX IF NOT EXISTS idx_collection_logs_collector     ON collection_logs (collector, run_at, status);

-- YouTube API key pool
-- Multiple keys are stored here and rotated automatically when quota is exhausted
CREATE TABLE IF NOT EXISTS youtube_api_keys (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    created_at      TIMESTAMPTZ DEFAULT NOW(),
    updated_at      TIMESTAMPTZ DEFAULT NOW(),
    key_label       TEXT NOT NULL UNIQUE,   -- e.g. "key_01", "key_02"
    api_key         TEXT NOT NULL,          -- encrypted at rest (AES-256)
    daily_quota     INTEGER DEFAULT 10000,  -- units per day
    used_today      INTEGER DEFAULT 0,      -- resets at midnight
    quota_reset_at  TIMESTAMPTZ,            -- when used_today was last reset
    is_active       BOOLEAN DEFAULT TRUE,
    last_error      TEXT                    -- last quota error message if any
);
```

---

## 5. Keywords and Source Constants (config.py)

```python
# NOTE: All keyword values are in Japanese as required by Japanese platforms
# (X, Instagram, Yahoo, YouTube, Google Trends).
# English translations are in comments for readability only.
# DO NOT replace Japanese values with English — English keywords return zero results.

# ---------------------------------------------------------------------------
# X search keywords
# ---------------------------------------------------------------------------

# -- Core: Japan-Korea matching / relationships (L1) --
X_KEYWORDS_CORE = [
    "韓国人彼氏",          # Korean boyfriend
    "韓国男子",            # Korean guys
    "日韓カップル",         # Japan-Korea couple
    "韓国人と付き合う",     # dating a Korean person
    "韓国旅行 出会い",      # Korea trip meetup
    "マッチングアプリ 韓国人", # matching app Korean
    "韓国男性 好き",        # like Korean men
]

# -- Korea Life Prep: practical info (L2) --
X_KEYWORDS_LIFE_PRACTICAL = [
    "韓国ワーホリ 実際",    # Korean working holiday reality
    "韓国ワーホリ 生活費",  # Korean working holiday monthly budget
    "韓国一人暮らし",       # living alone in Korea
    "韓国ワーホリ アルバイト", # Korean working holiday part-time job
    "韓国ワーホリ 住む場所", # Korean working holiday accommodation
]

# -- Korea Life Prep: emotional / adjustment (L3) --
X_KEYWORDS_LIFE_EMOTIONAL = [
    "韓国ワーホリ 寂しい",  # Korean working holiday loneliness
    "韓国ワーホリ つらい",  # Korean working holiday hardships
    "韓国ワーホリ 不安",    # Korean working holiday anxieties
    "韓国 友達 作り方",     # making friends in Korea from zero
    "韓国留学 寂しい",      # Korean study abroad loneliness
]

# -- Korea Life Prep: meeting people / bridge (L4) --
X_KEYWORDS_BRIDGE = [
    "韓国ワーホリ 出会い",  # Korea working holiday relationship
    "韓国で出会い",         # met someone in Korea
    "韓国ワーホリ 彼氏",    # Korean working holiday boyfriend
    "韓国滞在中 恋愛",      # dating while in Korea
]

# Combined list passed to x_collector.py
X_KEYWORDS = (
    X_KEYWORDS_CORE
    + X_KEYWORDS_LIFE_PRACTICAL
    + X_KEYWORDS_LIFE_EMOTIONAL
    + X_KEYWORDS_BRIDGE
)

# ---------------------------------------------------------------------------
# Instagram hashtags
# ---------------------------------------------------------------------------
INSTAGRAM_HASHTAGS = [
    # Core
    "韓国男子",            # Korean guys
    "日韓カップル",         # Japan-Korea couple
    "韓国人彼氏",          # Korean boyfriend
    "韓国旅行",            # Korea trip
    "韓国好きな人と繋がりたい", # connect with Korea fans
    # Korea Life Prep
    "韓国ワーキングホリデー",  # Korean working holiday
    "韓国留学",            # Korea study abroad
    "韓国生活",            # living in Korea
]

# ---------------------------------------------------------------------------
# Yahoo Chiebukuro search queries
# ---------------------------------------------------------------------------
YAHOO_QUERIES = [
    # Core
    "韓国男性と付き合う",   # dating a Korean man
    "韓国人彼氏 作り方",    # how to get a Korean boyfriend
    "日韓カップル きっかけ", # how Japan-Korea couples meet
    "マッチングアプリ 韓国人", # matching app Korean person
    "韓国旅行 韓国男性 出会い", # Korea trip meeting Korean men
    # Korea Life Prep: adjustment (L3)
    "韓国ワーホリ 不安",    # worried about Korean working holiday
    "韓国 友達 作り方",     # making friends in Korea
    "韓国ワーホリ つらい",  # hardest things about Korean working holiday
    # Korea Life Prep: bridge (L4)
    "韓国ワーホリ 恋愛",    # dating during Korean working holiday
    "韓国ワーホリ 韓国人 出会い", # meeting Korean men during working holiday
]

# ---------------------------------------------------------------------------
# YouTube search queries
# ---------------------------------------------------------------------------
YOUTUBE_QUERIES = [
    # Core
    "韓国人彼氏 リアル",    # Korean boyfriend reality
    "日韓カップル 実際",    # Japan-Korea couple reality
    "韓国男性と付き合って",  # dating a Korean man
    "韓国旅行 出会い",      # Korea trip meetup
    # Korea Life Prep
    "韓国ワーキングホリデー リアル", # Korean working holiday reality
    "韓国生活 日本人女性",  # living in Korea as Japanese woman
]

# ---------------------------------------------------------------------------
# Google Trends keywords
# NOTE: pytrends normalizes scores within each batch of 5. Because these 7
# keywords span 2 batches, raw scores are NOT directly comparable across batches.
# Use "韓国人彼氏" as an anchor keyword in every batch to maintain comparability.
# ---------------------------------------------------------------------------
TRENDS_KEYWORDS = [
    "韓国人彼氏",          # Korean boyfriend  ← anchor keyword (always include in every batch)
    "韓国旅行",            # Korea trip
    "日韓カップル",         # Japan-Korea couple
    "マッチングアプリ",     # matching app
    "韓国男性",            # Korean men
    "韓国ワーキングホリデー", # Korean working holiday
    "韓国留学",            # Korea study abroad
]
# IMPORTANT: When batching TRENDS_KEYWORDS for pytrends, always include "韓国人彼氏"
# as a fixed member of each batch so all scores are normalized to the same anchor.

# ---------------------------------------------------------------------------
# RSS feed sources
# ---------------------------------------------------------------------------
# Keywords are used to filter articles — must be in Japanese to match Japanese articles.
RSS_FEEDS = [
    # -- Core news sources --
    {
        "name": "NHK_news",
        "url": "https://www.nhk.or.jp/rss/news/cat0.xml",
        "keywords": [
            "韓国",            # Korea
            "マッチングアプリ", # matching app
            "ロマンス詐欺",    # romance scam
            "出会い",          # meetup/encounter
        ],
    },
    {
        "name": "cancam",
        "url": "https://cancam.jp/feed",
        "keywords": [
            "韓国",            # Korea
            "韓国人彼氏",      # Korean boyfriend
            "外国人彼氏",      # foreign boyfriend
            "恋愛",            # romance/love
        ],
    },
    {
        "name": "with_online",
        "url": "https://with-online.com/feed",
        "keywords": [
            "韓国",            # Korea
            "外国人",          # foreigner
            "恋愛",            # romance/love
            "マッチングアプリ", # matching app
        ],
    },
    # NOTE: Working Holiday blog RSS feeds were considered but dropped.
    # Individual blogs go inactive unpredictably (typically after the WHV period ends).
    # Working holiday content (daily life, cost of living, emotions, meetups) is
    # covered instead by X, Yahoo, and YouTube keyword collectors.
    # See X_KEYWORDS_LIFE_PRACTICAL, X_KEYWORDS_LIFE_EMOTIONAL, X_KEYWORDS_BRIDGE.
]

# ---------------------------------------------------------------------------
# Official sources — visa / immigration info (change detection only)
# ---------------------------------------------------------------------------
# WARNING: Do NOT auto-collect or auto-publish content from these sources.
# Monitor for changes, then manually verify and write content from scratch.
OFFICIAL_SOURCES = [
    {
        "name": "Korean Embassy Japan — Working Holiday Visa",
        "url": "https://overseas.mofa.go.kr/jp-ja/brd/m_1295/list.do",
        "check_frequency": "weekly",
        "action_on_change": "manual_review",
    },
    {
        "name": "Korea Immigration Service",
        "url": "https://www.immigration.go.kr",
        "check_frequency": "weekly",
        "action_on_change": "manual_review",
    },
]

# ---------------------------------------------------------------------------
# Competitor accounts to monitor
# ---------------------------------------------------------------------------
COMPETITOR_ACCOUNTS = [
    {"platform": "instagram", "account": "dramatch_official"},
    {"platform": "x", "account": "dramatch_jp"},
    # Add more accounts after research
]

# ---------------------------------------------------------------------------
# Apify Actor IDs
# ---------------------------------------------------------------------------
APIFY_X_ACTOR = "apidojo/tweet-scraper"
APIFY_INSTAGRAM_ACTOR = "apify/instagram-hashtag-scraper"

# ---------------------------------------------------------------------------
# Canonical keyword group names
# Must match exactly what is stored in admin_keywords.keyword_group
# ---------------------------------------------------------------------------
KEYWORD_GROUP_X_CORE           = "x_core"
KEYWORD_GROUP_X_LIFE_PRACTICAL = "x_life_practical"
KEYWORD_GROUP_X_LIFE_EMOTIONAL = "x_life_emotional"
KEYWORD_GROUP_X_BRIDGE         = "x_bridge"
KEYWORD_GROUP_INSTAGRAM        = "instagram"
KEYWORD_GROUP_YAHOO            = "yahoo"
KEYWORD_GROUP_YOUTUBE          = "youtube"
KEYWORD_GROUP_TRENDS           = "trends"

# ---------------------------------------------------------------------------
# Fallback keywords (used if DB query fails in load_keywords())
# Keys must match KEYWORD_GROUP_* constants above
# ---------------------------------------------------------------------------
FALLBACK_KEYWORDS = {
    KEYWORD_GROUP_X_CORE:           X_KEYWORDS_CORE,
    KEYWORD_GROUP_X_LIFE_PRACTICAL: X_KEYWORDS_LIFE_PRACTICAL,
    KEYWORD_GROUP_X_LIFE_EMOTIONAL: X_KEYWORDS_LIFE_EMOTIONAL,
    KEYWORD_GROUP_X_BRIDGE:         X_KEYWORDS_BRIDGE,
    KEYWORD_GROUP_INSTAGRAM:        INSTAGRAM_HASHTAGS,
    KEYWORD_GROUP_YAHOO:            YAHOO_QUERIES,
    KEYWORD_GROUP_YOUTUBE:          YOUTUBE_QUERIES,
    KEYWORD_GROUP_TRENDS:           TRENDS_KEYWORDS,
}

# ---------------------------------------------------------------------------
# Content draft category labels
# Maps category INTEGER (1–4) used in content_drafts table to human-readable names
# Corresponds to the L1–L4 funnel stages in X_KEYWORDS grouping
# ---------------------------------------------------------------------------
CATEGORY_LABELS = {
    1: "Core — Japan-Korea matching / relationships",
    2: "Korea Life Practical — working holiday / living info",
    3: "Korea Life Emotional — adjustment / anxieties",
    4: "Bridge — meeting people / relationships while in Korea",
}
```

---

## 6. Collector Implementation Details

### 6-1. base_collector.py

**Purpose:** Base class inherited by all collectors. Handles shared logic: dedup check, DB upsert, logging, error handling.

**Interface:**
```
class BaseCollector:
    __init__(self)
        - Initialize Supabase client from db/client.py
        - Set up logger (file + stdout)

    save_to_db(self, table: str, records: list[dict]) -> tuple[int, int]
        - Upsert records into Supabase table
        - Returns (saved_count, skipped_count)
        - On individual record failure: log and skip, do not abort

    log_run(self, collector: str, status: str, saved: int, skipped: int, error: str = None)
        - Insert row into collection_logs table

    run(self)
        - Override in each subclass
        - Wrap execution in try/except
        - Always call log_run() at the end regardless of success/failure
```

**Error handling rules:**
- Individual record insert failure → skip and continue (never abort the whole run)
- Full collector failure → log status='failed' to collection_logs
- All exceptions written to logs/{collector_name}.log

---

### 6-2. rss_collector.py

**Schedule:** Every 6 hours (00:00, 06:00, 12:00, 18:00 KST)

**Flow:**
```
1. Iterate over config.RSS_FEEDS
2. Parse each feed URL with feedparser
3. For each entry, check if title or summary contains any of the feed's keywords
4. If matched, upsert into news_articles
   - Unique key: url
5. Call log_run() with results
```

**Field mapping:**
```
feedparser entry     → DB column
entry.link           → url
entry.title          → title
entry.summary        → summary (strip HTML tags with BeautifulSoup)
feed config["name"]  → source
entry.published      → published_at (parse with dateutil.parser)
matched keyword      → matched_keyword
```

**Notes:**
- If published_at is missing, fall back to collected_at
- Strip HTML from summary using BeautifulSoup before storing

---

### 6-3. trends_collector.py

**Schedule:** Daily at 07:00 KST

**Flow:**
```
1. Initialize pytrends TrendReq(hl='ja-JP', tz=540)
2. Group config.TRENDS_KEYWORDS into batches of 5
   - IMPORTANT: always include config.TRENDS_KEYWORDS[0] ("韓国人彼氏") as the
     first element of every batch. pytrends normalizes scores within each batch,
     so without a shared anchor keyword the scores across batches are not comparable.
     Example: batch1=["韓国人彼氏","韓国旅行","日韓カップル","マッチングアプリ","韓国男性"]
              batch2=["韓国人彼氏","韓国ワーキングホリデー","韓国留学"]
3. For each batch, call build_payload(keywords, timeframe='now 7-d', geo='JP')
4. Call interest_over_time() to get daily interest data
5. Extract today's interest_score for each keyword (skip the anchor in non-first batches)
6. Upsert into trends table using (keyword, trend_date, region, period) as the unique key
   - Set trend_date = date.today() explicitly (do not rely on collected_at for dedup)
7. Sleep 5 seconds between batches
```

**Notes:**
- pytrends is an unofficial API — rate limits may apply
- Retry up to 3 times on failure with exponential backoff (2s, 4s, 8s)
- pytrends may break silently if Google changes their AJAX endpoint (returns empty DataFrame
  with no exception). Add a post-fetch check: if interest_over_time() returns an empty
  DataFrame, treat it as a failure and trigger the retry loop.

---

### 6-4. yahoo_collector.py

**Schedule:** Daily at 08:00 KST

**Flow:**
```
1. Iterate over config.YAHOO_QUERIES
2. Build search URL:
   https://chiebukuro.yahoo.co.jp/search?q={query}&flg=3
   (flg=3 = resolved questions only)
3. GET request with browser-like User-Agent header
4. Parse question list with BeautifulSoup
5. For each question, GET the detail page to extract best_answer
6. Upsert into yahoo_qa table
   - Unique key: url
7. Sleep 2–3 seconds between requests
```

**Target HTML selectors** (verify against live page before implementation):
```
Question title:   .Question__title  (or equivalent)
Question URL:     href on question link
Answer count:     .Answer__count
Best answer text: .BestAnswer__content
Posted date:      .Question__date
```

**Notes:**
- Check robots.txt before crawling. If commercial crawling is prohibited, replace with an Apify Actor
- Max 20 results per page, max 2 pages per query (≤200 records/day total)
- Log failed URLs separately for retry on next run

---

### 6-5. youtube_collector.py

**Schedule:** Daily at 08:30 KST

**Flow:**
```
1. Iterate over config.YOUTUBE_QUERIES
2. Call search.list:
   - q: query string
   - type: video
   - regionCode: JP
   - relevanceLanguage: ja
   - maxResults: 10
   - order: viewCount
3. Collect returned video_ids
4. Call videos.list with video_ids to get statistics
5. For each video_id, call commentThreads.list:
   - maxResults: 20
   - order: relevance
6. Upsert into youtube_videos table
   - Unique key: video_id
   - Store top_comments as JSONB array
```

**API unit budget:**
```
search.list:          100 units/call
videos.list:          1 unit/call
commentThreads.list:  1 unit/call

With 4 queries × 10 results:
  search:   4 × 100 = 400 units
  videos:   40 × 1  = 40 units
  comments: 40 × 1  = 40 units
Daily total: ~480 units (4.8% of 10,000 limit)
```

**top_comments JSONB structure:**
```json
[
  {
    "text": "comment content",
    "likes": 42,
    "published_at": "2025-01-01T00:00:00Z"
  }
]
```

**Notes:** Do not store author names to avoid storing personal identifiers.

---

### 6-6. x_collector.py

**Schedule:** Twice a week — Tuesday and Friday at 09:00 KST

**Flow:**
```
1. Iterate over config.X_KEYWORDS
2. Call Apify API to run APIFY_X_ACTOR with input:
   {
     "searchTerms": [keyword],
     "maxItems": 100,
     "lang": "ja",
     "minimumFavorites": 30,
     "start": "<date 7 days ago>"
   }
3. Poll Actor run status until completed or failed (max wait: 30 min)
4. Download dataset results
5. Upsert into x_posts table
   - Unique key: post_id
6. Sleep 10 seconds between keywords
```

**Field mapping:**
```
Apify result field    → DB column
tweet.id              → post_id
tweet.text            → content
tweet.author.id       → author_id
tweet.hashtags        → hashtags (array)
tweet.likeCount       → likes
tweet.retweetCount    → retweets
tweet.replyCount      → replies
tweet.createdAt       → posted_at
search keyword        → search_keyword
```

**Notes:**
- Log Apify Actor run ID in collection_logs for cost monitoring
- On Actor failure: log error and move to next keyword (do not abort)

---

### 6-7. instagram_collector.py

**Schedule:** Twice a week — Tuesday and Friday at 10:00 KST

**Flow:**
```
1. Iterate over config.INSTAGRAM_HASHTAGS
2. Call Apify API to run APIFY_INSTAGRAM_ACTOR with input:
   {
     "hashtags": [hashtag],
     "resultsLimit": 50,
     "addParentData": false
   }
3. Poll until completed (max wait: 30 min)
4. Download results
5. Upsert into instagram_posts table
   - Unique key: post_id
```

**Field mapping:**
```
Apify result field     → DB column
post.id                → post_id
post.caption           → caption
post.hashtags          → hashtags (array)
post.likesCount        → likes
post.commentsCount     → comments
post.type              → post_type
post.timestamp         → posted_at
search hashtag         → search_keyword
```

---

### 6-8. competitor_collector.py

**Schedule:** Daily at 09:00 KST

**Flow:**
```
1. Iterate over config.COMPETITOR_ACCOUNTS
2. Branch by platform:
   - instagram → Apify apify/instagram-profile-scraper
   - x         → Apify apidojo/twitter-user-scraper
   Input: { "usernames": [account_name], "maxItems": 10 }
3. Collect latest 10 posts per account
4. Upsert into competitor_posts table
   - Unique key: post_id
```

---

## 6-9. YouTube API Key Rotation (youtube_collector.py)

**Purpose:** Avoid hitting the 10,000 unit/day quota limit by distributing requests
across multiple API keys. Keys are stored in the `youtube_api_keys` DB table
and managed via the Admin page.

**Rotation logic:**
```
1. On collector startup, load all active keys from youtube_api_keys table
   ordered by used_today ASC (least used first)
2. Use the key with lowest usage for the current request
3. After each API call, increment used_today for that key in DB
4. If a key returns HTTP 429 (quota exceeded):
   a. Mark that key's is_active = FALSE for the day
   b. Log the error in last_error column
   c. Switch to the next available key automatically
   d. Send Slack alert: "YouTube API key {label} quota exhausted"
5. If ALL keys are exhausted:
   a. Abort collector run
   b. Log status='failed' in collection_logs
   c. Send Slack alert: "All YouTube API keys exhausted — collector aborted"
6. At midnight KST (cron): reset used_today = 0 and is_active = TRUE for all keys
```

**Key reset cron job:**
```cron
# Reset YouTube API key quotas at midnight KST
0 0 * * * cd /home/ubuntu/itto-pipeline && python -m scripts.reset_youtube_quotas >> logs/quota_reset.log 2>&1
```

---

## 6-10. Slack Alert System (alerts/slack.py)

**Purpose:** Send real-time alerts to a designated Slack channel when batch jobs
fail, API quotas are exceeded, or data volumes fall below thresholds.

**Interface:**
```python
class SlackAlerter:
    def __init__(self):
        # Load SLACK_WEBHOOK_URL from environment

    def send(self, level: str, title: str, message: str, details: dict = None):
        # level: "error" | "warning" | "info"
        # Formats message as Slack Block Kit attachment
        # color: error=red, warning=yellow, info=green
        # Sends via HTTP POST to webhook URL
        # On send failure: write to local log only (never raise exception)

    def collector_failed(self, collector: str, error: str):
        # Shorthand for full collector failure alerts

    def quota_exceeded(self, service: str, key_label: str = None):
        # Shorthand for API quota alerts

    def low_data_volume(self, source: str, count: int, threshold: int):
        # Shorthand for POC validation threshold alerts
```

**Slack message format:**
```
[ERROR] x_collector failed
Collector: x_collector
Time: 2025-01-01 09:15 KST
Error: Apify Actor timeout after 30 minutes
Run ID: abc-123
```

**Alert trigger points:**

| Trigger | Level | Message |
|---|---|---|
| Collector status='failed' | error | "{collector} failed: {error_message}" |
| YouTube key quota exhausted | warning | "YouTube key {label} quota exhausted, switching to next key" |
| All YouTube keys exhausted | error | "All YouTube API keys exhausted — collector aborted" |
| Apify Actor timeout | error | "{collector} Apify Actor timed out after 30 min" |
| POC data volume below threshold | warning | "{source} collected only {count} records (threshold: {min})" |
| Admin page login failure (3+ attempts) | warning | "Admin login failed 3 times from IP {ip}" |

**Integration with base_collector.py:**
```python
# In base_collector.py log_run():
if status == 'failed':
    SlackAlerter().collector_failed(
        collector=collector_name,
        error=error_message
    )
```

---

## 6-11. Admin Page (admin/)

**Purpose:** Web UI for managing all pipeline configuration without touching code or
redeploying. Runs as a FastAPI app on the same VPS, accessible via browser.

**Tech stack:**
- FastAPI + Jinja2 templates (server-side rendered, no frontend build step needed)
- Basic auth via HTTP session (username/password set in .env)
- Runs on port 8080, proxied through nginx with HTTPS

**Access:**
```
URL: https://your-vps-domain.com:8080/admin
Auth: username + password (set in .env, password hashed with bcrypt)
```

**Pages and features:**

### Page 1. Keywords (/admin/keywords)

Displays all keyword groups as editable tables. Changes take effect on the next
collector run (collectors read from DB at runtime, not from config.py).

```
Keyword Groups displayed:
- X Core Keywords
- X Life Practical Keywords
- X Life Emotional Keywords
- X Bridge Keywords
- Instagram Hashtags
- Yahoo Queries
- YouTube Queries
- Google Trends Keywords

Actions per keyword:
- Toggle active/inactive (checkbox)
- Edit keyword value (inline edit)
- Edit English label (inline edit)
- Delete keyword
- Add new keyword to group
```

**Runtime loading in collectors:**
```python
# In base_collector.py __init__():
def load_keywords(self, group: str) -> list[str]:
    # Query admin_keywords table for active keywords in group
    # Falls back to config.py hardcoded values if DB query fails
    rows = supabase.table("admin_keywords")
        .select("keyword_value")
        .eq("keyword_group", group)
        .eq("is_active", True)
        .execute()
    return [r["keyword_value"] for r in rows.data] or config.FALLBACK_KEYWORDS[group]
```

---

### Page 2. YouTube API Keys (/admin/api_keys)

Manages the YouTube API key pool. API key values are stored encrypted (AES-256)
and displayed masked in the UI (show last 4 chars only).

```
Table columns:
- Label (e.g. key_01)
- API Key (masked: ••••••••••••abcd)
- Daily Quota (editable)
- Used Today (read-only, with progress bar)
- Quota Reset At (read-only)
- Active (toggle)
- Last Error (read-only)
- Actions: Edit / Delete

Actions:
- Add new key (label + API key value)
- Edit quota limit per key
- Toggle active/inactive
- Delete key
- "Reset all quotas" button (manual reset without waiting for midnight cron)
```

**Encryption:**
```python
# API keys are encrypted before DB insert and decrypted at runtime
# Use Python cryptography library (Fernet / AES-256-CBC)
# Encryption key: YOUTUBE_KEY_ENCRYPTION_KEY from .env (NOT ADMIN_SECRET_KEY)
# ADMIN_SECRET_KEY is for session signing only — keep the two keys separate
# so rotating the session key does not invalidate stored API keys
# Never store raw API key values in DB
```

---

### Page 3. Collection Logs (/admin/logs)

Read-only view of the collection_logs table with filtering.

```
Filters:
- Collector name (dropdown)
- Status (all / success / partial / failed)
- Date range

Table columns:
- Run At
- Collector
- Status (color-coded: green/yellow/red)
- Records Saved
- Records Skipped
- Error Message (expandable)

Features:
- Pagination (50 rows per page)
- Auto-refresh every 60 seconds
- Export to CSV
```

---

**Admin page cron entry (start on VPS boot):**
```bash
# In /etc/systemd/system/itto-admin.service
[Unit]
Description=ITTO Admin Page
After=network.target

[Service]
User=ubuntu
WorkingDirectory=/home/ubuntu/itto-pipeline
ExecStart=uvicorn admin.main:app --host 127.0.0.1 --port 8080
# IMPORTANT: bind to 127.0.0.1, NOT 0.0.0.0
# nginx proxies to localhost — direct access to port 8080 must never be exposed
Restart=always

[Install]
WantedBy=multi-user.target
```

```cron
# ITTO Pipeline Cron Jobs
# Server timezone: Asia/Seoul (KST = UTC+9)

# RSS news — every 6 hours
0 0,6,12,18 * * * cd /home/ubuntu/itto-pipeline && python -m collectors.rss_collector >> logs/rss.log 2>&1

# Google Trends — daily at 07:00
0 7 * * * cd /home/ubuntu/itto-pipeline && python -m collectors.trends_collector >> logs/trends.log 2>&1

# Yahoo Chiebukuro — daily at 08:00
0 8 * * * cd /home/ubuntu/itto-pipeline && python -m collectors.yahoo_collector >> logs/yahoo.log 2>&1

# YouTube — daily at 08:30
30 8 * * * cd /home/ubuntu/itto-pipeline && python -m collectors.youtube_collector >> logs/youtube.log 2>&1

# Competitor accounts — daily at 09:00
0 9 * * * cd /home/ubuntu/itto-pipeline && python -m collectors.competitor_collector >> logs/competitor.log 2>&1

# X scraping — Tuesday and Friday at 09:00
0 9 * * 2,5 cd /home/ubuntu/itto-pipeline && python -m collectors.x_collector >> logs/x.log 2>&1

# Instagram scraping — Tuesday and Friday at 10:00
0 10 * * 2,5 cd /home/ubuntu/itto-pipeline && python -m collectors.instagram_collector >> logs/instagram.log 2>&1

# Claude analysis + draft generation — every Monday at 10:00 (activate in Phase 4)
# 0 10 * * 1 cd /home/ubuntu/itto-pipeline && python -m analyzer.claude_analyzer >> logs/analyzer.log 2>&1
```

---

## 8. requirements.txt

```
# Core pipeline
supabase==2.3.0
feedparser==6.0.11
pytrends==4.9.2
beautifulsoup4==4.12.3
requests==2.31.0
python-dateutil==2.9.0
google-api-python-client==2.118.0
apify-client==1.7.0
python-dotenv==1.0.1

# Admin page
fastapi==0.111.0
uvicorn==0.30.0
jinja2==3.1.4
python-multipart==0.0.9    # form handling
bcrypt==4.1.3              # password hashing
itsdangerous==2.2.0        # session signing

# YouTube API key encryption
cryptography==42.0.8

# Slack alerts
slack-sdk==3.27.2

# Phase 5
anthropic==0.34.0
notion-client==2.2.1
```

---

## 9. Implementation Phases

### Phase 1 — Foundation (Day 1)
```
[ ] Create .env and fill in API keys
    - Generate YOUTUBE_KEY_ENCRYPTION_KEY with:
      python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
[ ] Install requirements.txt
[ ] Write config.py
    - All keyword values must be Japanese strings (English in comments only)
    - Include KEYWORD_GROUP_* constants, FALLBACK_KEYWORDS dict, CATEGORY_LABELS dict
[ ] Write db/client.py (Supabase singleton)
[ ] Write and run scripts/setup_db.py → verify all tables created in Supabase dashboard
    (includes admin_keywords, youtube_api_keys tables, performance indexes)
[ ] Write collectors/base_collector.py
    - load_keywords() must use KEYWORD_GROUP_* constants as group names
[ ] Write alerts/slack.py and verify webhook connection
[ ] Set up logrotate for logs/ directory:
    Create /etc/logrotate.d/itto-pipeline with:
      /home/ubuntu/itto-pipeline/logs/*.log {
          daily
          rotate 14
          compress
          missingok
          notifempty
      }
```

### Phase 2 — Lightweight Collectors (Day 1–2)
```
[ ] Implement rss_collector.py → run standalone, verify rows in news_articles
[ ] Implement trends_collector.py → run standalone, verify rows in trends
[ ] Register RSS and Trends cron jobs on VPS
[ ] Confirm cron execution via collection_logs
[ ] Confirm Slack alert fires on simulated failure
```

### Phase 3 — Crawling Collectors (Day 3–4)
```
[ ] Implement yahoo_collector.py → run standalone, verify rows in yahoo_qa
[ ] Implement youtube_collector.py with multi-key rotation
    → add at least 2 API keys to youtube_api_keys table
    → verify key switching logic works by temporarily setting one key's quota to 0
[ ] Implement competitor_collector.py → run standalone, verify rows in competitor_posts
[ ] Write scripts/reset_youtube_quotas.py
[ ] Register new cron jobs including midnight quota reset
```

### Phase 4 — Apify Collectors + Admin Page (Day 5–7)
```
[ ] Create Apify account and get API token
[ ] Implement x_collector.py → test with 1 keyword first
[ ] Implement instagram_collector.py → test with 1 hashtag first
[ ] Register remaining cron jobs
[ ] Run scripts/health_check.py to confirm all collectors operational

[ ] Implement admin/main.py (FastAPI app skeleton + basic auth)
[ ] Implement admin/routes/keywords.py
    → seed admin_keywords table from config.py existing values
    → verify collectors load keywords from DB correctly
[ ] Implement admin/routes/api_keys.py
    → verify YouTube key encryption/decryption works
    → add all YouTube API keys via admin page
[ ] Implement admin/routes/logs.py
[ ] Set up nginx reverse proxy for admin page
[ ] Set up systemd service for admin page auto-start
[ ] Verify admin page accessible via HTTPS
```

### Phase 5 — Analysis + Output (End of Week 1)
```
[ ] Implement analyzer/claude_analyzer.py with two analysis blocks:
    - Block 1: Core matching / Japan-Korea relationship trends (original)
    - Block 2: Korea Life Preparation trends (new — see prompt spec below)
[ ] Set up Notion DB and connect via API
[ ] Run first weekly analysis manually, review output quality
[ ] Uncomment Claude analyzer cron job
[ ] Set up Make.com scenario for OFFICIAL_SOURCES change detection
```

#### claude_analyzer.py — Korea Life Preparation Analysis Block

Add the following as a second analysis block in the weekly Claude prompt,
after the existing core matching analysis:

```python
KOREA_LIFE_ANALYSIS_PROMPT = """
--- Korea Life Preparation Content Analysis ---

From the working holiday / study abroad related data collected this week
(filter by search_keyword containing: working holiday, study abroad, living alone,
cost of living, making friends, loneliness, meetup during working holiday):

Analyze and return JSON with the following fields:

1. top_anxieties (list of 3):
   Most common concerns or worries among people preparing for Korean working holiday.
   Include: topic, frequency_signal (high/medium/low), sample_sentiment

2. practical_info_gaps (list of 2):
   Topics where questions appear frequently but good answers are scarce.
   These are content opportunities for L1/L2 categories.

3. bridge_content_topics (list of 3):
   Topics that naturally connect working holiday prep with meeting someone / relationships.
   These feed directly into L4 bridge content.
   Include: topic, suggested_angle, urgency (timely/evergreen)

4. avoid_topics (list):
   Topics generating negative reactions or that seem too sensitive this week.

Output format: JSON only. No preamble or markdown formatting.
"""
```

---

## 10. POC Validation (After 1–2 Weeks)

### Data volume check
```sql
SELECT
    'x_posts'          AS source, COUNT(*) AS weekly_count
    FROM x_posts         WHERE collected_at > NOW() - INTERVAL '7 days'
UNION ALL
SELECT 'instagram_posts', COUNT(*)
    FROM instagram_posts WHERE collected_at > NOW() - INTERVAL '7 days'
UNION ALL
SELECT 'news_articles',   COUNT(*)
    FROM news_articles   WHERE collected_at > NOW() - INTERVAL '7 days'
UNION ALL
SELECT 'yahoo_qa',        COUNT(*)
    FROM yahoo_qa        WHERE collected_at > NOW() - INTERVAL '7 days'
UNION ALL
SELECT 'youtube_videos',  COUNT(*)
    FROM youtube_videos  WHERE collected_at > NOW() - INTERVAL '7 days'
UNION ALL
SELECT 'trends',          COUNT(*)
    FROM trends          WHERE collected_at > NOW() - INTERVAL '7 days';
```

### Collector stability check
```sql
SELECT
    collector,
    status,
    COUNT(*)            AS runs,
    SUM(records_saved)  AS total_saved,
    SUM(records_skipped) AS total_skipped
FROM collection_logs
WHERE run_at > NOW() - INTERVAL '7 days'
GROUP BY collector, status
ORDER BY collector;
```

### Pass/fail thresholds

| Source | Weekly minimum | Action if below threshold |
|---|---|---|
| X posts | 200 records | Add keywords or increase frequency |
| Instagram posts | 100 records | Add hashtags or increase frequency |
| RSS news | 30 records | Add more feed sources |
| Yahoo Q&A | 30 records | Add more queries |
| YouTube videos | 20 records | Add more search queries |

---

## 11. Constraints and Warnings

- **Yahoo Chiebukuro crawling:** Check robots.txt before running. If commercial crawling is disallowed, replace with an Apify Actor.
- **Instagram scraping:** Do NOT increase beyond twice a week during POC. IP ban risk rises sharply with higher frequency.
- **X rate limits:** Handled inside the Apify Actor, but keep maxItems at 100 per keyword.
- **YouTube API quota:** Managed via multi-key rotation. Monitor key statuses via Admin page. Add new keys before any key approaches exhaustion.
- **YouTube API key encryption:** `YOUTUBE_KEY_ENCRYPTION_KEY` in .env must be kept secure. If lost, all stored API keys must be re-entered via Admin page. This key is separate from `ADMIN_SECRET_KEY` (session signing) — rotating session keys must never affect stored API keys.
- **Admin page security:** Admin page must be served over HTTPS only. The service binds to 127.0.0.1 — never change to 0.0.0.0. Always proxy through nginx with SSL. Consider IP allowlisting for additional security.
- **Admin keyword changes:** Changes to keywords in Admin page take effect on the next collector run. There is no need to restart the collector process.
- **Slack webhook URL:** Treat as a secret. If leaked, rotate immediately in the Slack app settings and update .env.
- **Privacy:** Store only author_id, not author display names or any other personally identifiable fields.
- **Log rotation:** Configured in Phase 1 via /etc/logrotate.d/itto-pipeline (14-day retention, daily rotation). Verify logrotate is running: `logrotate -d /etc/logrotate.d/itto-pipeline`.
- **pytrends stability:** pytrends is an unofficial API that can break silently when Google updates their AJAX endpoint (returns empty DataFrame, no exception). If trends data volume drops to zero for 2+ consecutive days, check pytrends GitHub issues for a fix or switch to a paid alternative (SerpAPI, ScaleSerp).
- **Keywords must be Japanese:** All keyword values in config.py and admin_keywords table must be Japanese strings. English strings return zero results on Japanese platforms with no error. When adding new keywords via Admin page, always verify in Japanese.
