-- Associate an optional hero image with an English story.
-- The startup migration runner ignores duplicate-column errors on later boots.
CREATE TABLE IF NOT EXISTS home_hero_images (
    id INT AUTO_INCREMENT PRIMARY KEY,
    title VARCHAR(160) NOT NULL DEFAULT '',
    image_path VARCHAR(2048) NOT NULL,
    story_id INT NULL,
    sort_order INT NOT NULL DEFAULT 100,
    is_active TINYINT NOT NULL DEFAULT 1,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

ALTER TABLE home_hero_images ADD COLUMN story_id INT NULL;
