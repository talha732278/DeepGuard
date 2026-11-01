// Cents -> "$10" / "$12.50". Whole-dollar amounts drop the ".00".
export function formatPrice(cents, currency = 'usd') {
  const symbol = currency === 'usd' ? '$' : '';
  const dollars = cents / 100;
  const text = Number.isInteger(dollars) ? String(dollars) : dollars.toFixed(2);
  return `${symbol}${text}`;
}
