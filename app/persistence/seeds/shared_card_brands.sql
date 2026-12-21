INSERT INTO shared_card_brands (name) VALUES ('World'), ('Maximum'), ('Bonus');
INSERT INTO shared_card_brand_aliases (brand, value) VALUES
    ('World', 'Worldcard'),
    ('World', 'World Card');

-- Yalnızca açık banka bilgisi olmayan, doğrulanmış kart geçmişi için.
INSERT INTO shared_card_history (brand, bank_key)
SELECT candidates.brand, b.bank_key FROM banks b
JOIN (
    SELECT 'World' AS brand, 'yapi-kredi' AS bank_key
    UNION ALL SELECT 'World', 'vakifbank'
    UNION ALL SELECT 'Maximum', 'is-bankasi'
    UNION ALL SELECT 'Maximum', 'teb'
    UNION ALL SELECT 'Bonus', 'teb'
) AS candidates ON candidates.bank_key=b.bank_key AND b.is_default=1;
