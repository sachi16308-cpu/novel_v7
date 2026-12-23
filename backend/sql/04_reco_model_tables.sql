-- Recommendation model tables (WingSaga pipeline ported to this backend).
-- Created idempotently on startup by the numbered migration runner and again by
-- app/services/model_recs.py, so a missing table never breaks the home feed.

CREATE TABLE IF NOT EXISTS reco_user_interactions (
    user_id INT NOT NULL,
    book_id INT NOT NULL,
    score FLOAT NOT NULL DEFAULT 0,
    last_interaction_at TIMESTAMP NULL,
    PRIMARY KEY (user_id, book_id),
    INDEX idx_reco_interaction_book (book_id)
);

CREATE TABLE IF NOT EXISTS reco_user_profiles (
    user_id INT PRIMARY KEY,
    genre_affinity TEXT NULL,
    language_pref TEXT NULL,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS reco_story_popularity (
    book_id INT PRIMARY KEY,
    score DOUBLE NOT NULL DEFAULT 0,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    INDEX idx_reco_popularity_score (score)
);

CREATE TABLE IF NOT EXISTS reco_user_recommendations (
    user_id INT NOT NULL,
    book_id INT NOT NULL,
    `rank` SMALLINT NOT NULL,
    score FLOAT NOT NULL DEFAULT 0,
    PRIMARY KEY (user_id, book_id),
    INDEX idx_reco_recs_rank (user_id, `rank`)
);

CREATE TABLE IF NOT EXISTS reco_similar_stories (
    book_id INT NOT NULL,
    similar_book_id INT NOT NULL,
    `rank` SMALLINT NOT NULL,
    score FLOAT NOT NULL DEFAULT 0,
    PRIMARY KEY (book_id, similar_book_id),
    INDEX idx_reco_similar_rank (book_id, `rank`)
);

CREATE TABLE IF NOT EXISTS reco_similar_readers (
    user_id INT NOT NULL,
    similar_user_id INT NOT NULL,
    `rank` SMALLINT NOT NULL,
    score FLOAT NOT NULL DEFAULT 0,
    PRIMARY KEY (user_id, similar_user_id)
);

CREATE TABLE IF NOT EXISTS reco_model_meta (
    key_name VARCHAR(64) PRIMARY KEY,
    key_value VARCHAR(255) NOT NULL DEFAULT '',
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
