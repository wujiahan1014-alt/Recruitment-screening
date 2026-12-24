-- 招聘筛选助手 · 数据表结构
-- 说明：技能(skills)与项目经历(projects)在 resumes 中分两列存储，
--       技术点匹配度依据 skills 列，项目匹配度依据 projects 列。

PRAGMA journal_mode = WAL;

-- 职位表
CREATE TABLE IF NOT EXISTS jobs (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    job_name      TEXT    NOT NULL UNIQUE,   -- 职位名
    requirements  TEXT    NOT NULL DEFAULT '', -- 岗位要求（自然语言）
    skills        TEXT    NOT NULL DEFAULT '[]', -- 技能关键词 JSON 数组
    salary_min    INTEGER NOT NULL DEFAULT 0,  -- 薪资范围下限(K)
    salary_max    INTEGER NOT NULL DEFAULT 0,  -- 薪资范围上限(K)
    salary_text   TEXT    NOT NULL DEFAULT '', -- 薪资展示文本
    status        TEXT    NOT NULL DEFAULT '在招', -- 在招 / 暂停
    created_at    TEXT    NOT NULL DEFAULT (datetime('now','localtime'))
);

-- 简历表
CREATE TABLE IF NOT EXISTS resumes (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    name          TEXT    NOT NULL,
    skills        TEXT    NOT NULL DEFAULT '[]', -- 技能（独立列）
    projects      TEXT    NOT NULL DEFAULT '[]', -- 项目经历（独立列，JSON 数组）
    years         REAL    NOT NULL DEFAULT 0,    -- 工作年限
    expect_salary TEXT    NOT NULL DEFAULT '',   -- 期望薪资
    education     TEXT    NOT NULL DEFAULT '',
    current_title TEXT    NOT NULL DEFAULT '',   -- 当前岗位
    full_text     TEXT    NOT NULL DEFAULT '',   -- 简历全文
    source_file   TEXT    NOT NULL DEFAULT '',
    created_at    TEXT    NOT NULL DEFAULT (datetime('now','localtime')),
    UNIQUE(name, source_file)
);

-- 匹配结果表（后端算好写入，前端直接读取渲染）
CREATE TABLE IF NOT EXISTS matches (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id        INTEGER NOT NULL REFERENCES jobs(id)    ON DELETE CASCADE,
    resume_id     INTEGER NOT NULL REFERENCES resumes(id) ON DELETE CASCADE,
    tech_score    REAL    NOT NULL DEFAULT 0,  -- 技术点匹配度
    project_score REAL    NOT NULL DEFAULT 0,  -- 项目匹配度
    total_score   REAL    NOT NULL DEFAULT 0,  -- 总分
    reason        TEXT    NOT NULL DEFAULT '', -- 推荐理由（引用简历真实内容）
    hit_skills    TEXT    NOT NULL DEFAULT '[]',
    transferable_skills TEXT NOT NULL DEFAULT '[]', -- 同技术族可迁移的技能
    missing_skills TEXT   NOT NULL DEFAULT '[]',
    evidence      TEXT    NOT NULL DEFAULT '[]', -- 引用到的项目证据
    created_at    TEXT    NOT NULL DEFAULT (datetime('now','localtime')),
    updated_at    TEXT    NOT NULL DEFAULT (datetime('now','localtime')),
    UNIQUE(job_id, resume_id)
);

-- 面试表
CREATE TABLE IF NOT EXISTS interviews (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id         INTEGER NOT NULL REFERENCES jobs(id)    ON DELETE CASCADE,
    resume_id      INTEGER NOT NULL REFERENCES resumes(id) ON DELETE CASCADE,
    interview_time TEXT    NOT NULL,
    status         TEXT    NOT NULL DEFAULT '待面试',
    note           TEXT    NOT NULL DEFAULT '',
    created_at     TEXT    NOT NULL DEFAULT (datetime('now','localtime'))
);

-- 对话历史
CREATE TABLE IF NOT EXISTS chat_messages (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT    NOT NULL,
    role       TEXT    NOT NULL,
    content    TEXT    NOT NULL,
    payload    TEXT    NOT NULL DEFAULT '',
    created_at TEXT    NOT NULL DEFAULT (datetime('now','localtime'))
);

CREATE INDEX IF NOT EXISTS idx_matches_job ON matches(job_id, total_score DESC);
CREATE INDEX IF NOT EXISTS idx_interviews_job ON interviews(job_id);
