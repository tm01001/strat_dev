"""Read-only public market-data clients (Deribit, Binance public data, Polymarket Gamma/CLOB).

Every download is cached under data/raw/ (gitignored) so reruns do not refetch. No API keys, no signing,
no order placement.
"""
