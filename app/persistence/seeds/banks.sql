-- Yalnızca kurulum ve önceki şemaları okuma sırasında bellekte açılır.
CREATE TABLE seed_bank (bank_key TEXT PRIMARY KEY, name TEXT, domain TEXT, logo TEXT, old_domain TEXT);
CREATE TABLE seed_rule (bank_key TEXT, kind TEXT, value TEXT);
CREATE TABLE old_identity (token TEXT PRIMARY KEY, bank_key TEXT);

INSERT INTO seed_bank VALUES
    ('akbank', 'Akbank', 'akbank.com', 'akbank', ''),
    ('halkbank', 'Halkbank', 'halkbank.com.tr', 'halkbank', ''),
    ('is-bankasi', 'İş Bankası', 'isbank.com.tr', 'isbank', ''),
    ('qnb', 'QNB', 'qnb.com.tr', 'qnb', 'qnbfinansbank.com'),
    ('teb', 'TEB', 'teb.com.tr', 'teb', 'cepteteb.com.tr'),
    ('vakifbank', 'VakıfBank', 'vakifbank.com.tr', 'vakifbank', ''),
    ('yapi-kredi', 'Yapı Kredi', 'yapikredi.com.tr', 'yapikredi', ''),
    ('ziraat-bankasi', 'Ziraat Bankası', 'ziraatbank.com.tr', 'ziraatbank', '');

INSERT INTO seed_rule VALUES
    ('akbank', 'alias', 'Akbank T.A.Ş.'),
    ('akbank', 'brand', 'Akbank Axess'),
    ('akbank', 'brand', 'Axess'),
    ('akbank', 'brand', 'Axess Platinum'),
    ('akbank', 'brand', 'Axess Gold'),
    ('akbank', 'brand', 'Axess Classic'),
    ('akbank', 'brand', 'Wings'),
    ('halkbank', 'alias', 'Halk Bankası'),
    ('halkbank', 'alias', 'Türkiye Halk Bankası'),
    ('halkbank', 'brand', 'Paraf'),
    ('halkbank', 'brand', 'Paraf Gold'),
    ('halkbank', 'brand', 'Paraf Platinum'),
    ('is-bankasi', 'alias', 'Türkiye İş Bankası'),
    ('is-bankasi', 'alias', 'İşbank'),
    ('is-bankasi', 'alias', 'İş Bank'),
    ('qnb', 'alias', 'ONB'),
    ('qnb', 'alias', 'ONB Bank'),
    ('qnb', 'alias', 'ONB Banka'),
    ('qnb', 'alias', 'ONB Bankası'),
    ('qnb', 'alias', 'QNB Bank'),
    ('qnb', 'alias', 'QNB Bankası'),
    ('qnb', 'alias', 'QNB Finansbank'),
    ('qnb', 'alias', 'Finansbank'),
    ('qnb', 'alias', 'QNB Türkiye'),
    ('qnb', 'brand', 'CardFinans'),
    ('teb', 'alias', 'TEB Bank'),
    ('teb', 'alias', 'TEB Bankası'),
    ('teb', 'alias', 'CEPTETEB'),
    ('teb', 'alias', 'CEPTETEB Bank'),
    ('teb', 'alias', 'CEPTETEB Bankası'),
    ('teb', 'alias', 'Türk Ekonomi Bankası'),
    ('teb', 'brand', 'TEB Bonus'),
    ('teb', 'brand', 'TEB Maximum'),
    ('vakifbank', 'alias', 'Vakıf Bankası'),
    ('vakifbank', 'alias', 'Türkiye Vakıflar Bankası'),
    ('vakifbank', 'brand', 'VakıfBank Worldcard'),
    ('yapi-kredi', 'alias', 'Yapı ve Kredi Bankası'),
    ('yapi-kredi', 'alias', 'Yapı Kredi Bankası'),
    ('yapi-kredi', 'brand', 'Yapı Kredi Worldcard'),
    ('ziraat-bankasi', 'alias', 'Ziraat'),
    ('ziraat-bankasi', 'alias', 'T.C. Ziraat Bankası'),
    ('ziraat-bankasi', 'alias', 'Ziraat Bank'),
    ('ziraat-bankasi', 'alias', 'Ziraatbank'),
    ('ziraat-bankasi', 'brand', 'Bankkart'),
    ('ziraat-bankasi', 'brand', 'Bankkart Combo');

-- Eski kayıtların kimlik dönüşümü. Yeni ekstre tanımasında kullanılmaz.
INSERT INTO old_identity VALUES
    ('kuveytturk', 'kuveyt-turk'),
    ('garantibbva', 'garanti-bbva'),
    ('turkiyefinans', 'turkiye-finans'),
    ('vakifkatilim', 'vakif-katilim'),
    ('ziraatkatilim', 'ziraat-katilim'),
    ('albarakaturk', 'albaraka'),
    ('garanti', 'garanti-bbva'),
    ('garantibankasi', 'garanti-bbva'),
    ('ingbank', 'ing');
