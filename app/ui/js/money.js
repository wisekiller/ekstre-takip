const currency = new Intl.NumberFormat("tr-TR", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

export const displayAmount = (lira) => (lira == null ? "" : currency.format(lira));
export const money = (kurus) => displayAmount(kurus / 100) + " TL";
