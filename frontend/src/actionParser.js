const CATEGORY_PATTERN = /^[\p{L}\p{M} '\-’ʼ]+$/u;

// Prepare a draft locally. A write request must never fall through to the read-only AI chat.
export function readAction(text) {
  const request = text.trim().replace(/[.!?]+$/u, '');
  const intent = request.match(/^(?:будь ласка[, ]+)?(?:(?:можеш|можна|хочу|треба|потрібно)\s+)?(?:додай|додати|запиши|записати|створи|створити|внеси|внести|збережи|зберегти)(?=\s|$)/iu);
  if (!intent) return null;
  const typeMatch = request.match(/(?:^|\s)(витрат\p{L}*|дох\p{L}*|прибут\p{L}*)(?=\s|$)/iu);
  const amountMatch = request.match(/(?:^|\s)(\d+(?:[.,]\d{1,2})?)(?=\s|$)/u);
  const category = request.slice(intent[0].length)
    .replace(/(?:^|\s)(?:витрат\p{L}*|дох\p{L}*|прибут\p{L}*|транзакц\p{L}*|операц\p{L}*)(?=\s|$)/giu, '')
    .replace(amountMatch?.[1] || '', '')
    .replace(/(?:^|\s)(?:грн|гривень|гривні|гривня)(?=\s|$)/giu, '')
    .replace(/^\s*(?:на|за|в|у|для)\s+/iu, '')
    .replace(/\s+(?:на|за|в|у|для)\s*$/iu, '').trim();
  return {
    type: typeMatch && !/^витрат/iu.test(typeMatch[1]) ? 'income' : 'expense',
    amount: amountMatch?.[1]?.replace(',', '.') || '',
    category: category.length <= 100 && CATEGORY_PATTERN.test(category) ? category : '',
    date: '',
  };
}

export function validAction(action) {
  const amount = action.amount.trim().replace(',', '.');
  const category = action.category.trim();
  return /^\d{1,10}(?:\.\d{1,2})?$/.test(amount) && Number(amount) > 0 &&
    category.length <= 100 && /\p{L}/u.test(category) && CATEGORY_PATTERN.test(category) &&
    (!action.date || /^\d{4}-\d{2}-\d{2}$/.test(action.date));
}

export function readUpdateRequest(text) {
  const request = text.trim().replace(/[.!?]+$/u, '');
  if (!/^(?:будь ласка[, ]+)?(?:(?:можеш|можна|хочу|треба|потрібно)\s+)?(?:зміни|змінити|заміни|замінити|поміняй|поміняти|відредагуй|відредагувати|онови|оновити|виправ|виправити|скоригуй|скоригувати)(?=\s|$)/iu.test(request)) return null;
  const targetType = /(?:^|\s)дох\p{L}*(?=\s|$)/iu.test(request) ? 'income'
    : /(?:^|\s)витрат\p{L}*(?=\s|$)/iu.test(request) ? 'expense' : null;
  const monthNumbers = {
    січня: '01', лютого: '02', березня: '03', квітня: '04', травня: '05', червня: '06',
    липня: '07', серпня: '08', вересня: '09', жовтня: '10', листопада: '11', грудня: '12',
  };
  const dateMatch = /(?:^|\s)від\s+(\d{1,2})\s+(січня|лютого|березня|квітня|травня|червня|липня|серпня|вересня|жовтня|листопада|грудня)\s+(\d{4})(?=\s|$)/iu.exec(request);
  const targetDate = dateMatch && Number(dateMatch[1]) >= 1 && Number(dateMatch[1]) <= 31
    ? `${dateMatch[3]}-${monthNumbers[dateMatch[2].toLowerCase()]}-${dateMatch[1].padStart(2, '0')}` : '';
  const categoryMatch = /(?:^|\s)категор\p{L}*(?=\s|$)[\s\S]*?\s+на\s+([\p{L}\p{M} '\-’ʼ]+)$/iu.exec(request);
  const amountMatch = /(?:^|\s)сум\p{L}*(?=\s|$)[\s\S]*?\s+на\s+(\d+(?:[.,]\d{1,2})?)(?:\s+грн)?$/iu.exec(request);
  return {
    kind: 'update', targetType, targetDate,
    desiredCategory: categoryMatch?.[1]?.trim() || '',
    desiredAmount: amountMatch?.[1]?.replace(',', '.') || '',
  };
}
