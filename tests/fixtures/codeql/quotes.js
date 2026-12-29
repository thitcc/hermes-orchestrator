// Disposable CodeQL controls. No imports, I/O or connection to the plugin.
// The first two functions intentionally replace only the first quote.
function firstQuote(text) {
  return text.replace("'", "''");
}

function firstQuoteByPattern(text) {
  return text.replace(/'/, "''");
}

function everyQuote(text) {
  return text.replace(/'/g, "''");
}
