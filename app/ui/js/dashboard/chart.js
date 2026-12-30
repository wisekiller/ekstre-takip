// Tüm tutarlar kuruş. Dört eşit aralık her iki görünümde de aynı ölçeği verir.
export function chartStep(peak) {
    const unit = 10 ** Math.floor(Math.log10(Math.max(1, peak / 4)));
    return Math.max(1, Math.ceil(peak / 4 / unit) * unit);
}

const compact = new Intl.NumberFormat("tr-TR", { notation: "compact", maximumFractionDigits: 2 });

export function axisLabel(kurus) {
    return compact.format(kurus / 100).replace(/\s*B$/, " bin");
}
