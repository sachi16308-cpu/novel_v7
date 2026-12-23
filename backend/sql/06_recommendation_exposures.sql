CREATE TABLE IF NOT EXISTS recommendation_exposures (
    id BIGINT AUTO_INCREMENT PRIMARY KEY,
    user_id INT NOT NULL DEFAULT 0,
    visitor_id VARCHAR(64) NOT NULL DEFAULT '',
    story_id INT NOT NULL,
    feed_session_id VARCHAR(64) NOT NULL DEFAULT '',
    request_id VARCHAR(64) NOT NULL DEFAULT '',
    generation_id VARCHAR(64) NOT NULL DEFAULT '',
    section_key VARCHAR(64) NOT NULL DEFAULT '',
    language VARCHAR(64) NOT NULL DEFAULT '',
    served_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    expires_at TIMESTAMP NOT NULL,
    visible_at TIMESTAMP NULL,
    UNIQUE KEY uq_reco_exposure_generation
        (user_id, visitor_id, feed_session_id, generation_id, story_id, section_key),
    INDEX idx_reco_exposure_user_session (user_id, feed_session_id, served_at),
    INDEX idx_reco_exposure_visitor_session (visitor_id, feed_session_id, served_at)
);
