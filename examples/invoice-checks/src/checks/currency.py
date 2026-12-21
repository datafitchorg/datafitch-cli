from .base import Check


class KnownCurrency(Check):
    name = "known currency"

    def __init__(self, codes):
        self.codes = set(codes)

    def problems(self, invoices):
        code = invoices["currency"].fillna("").astype(str).str.strip().str.upper()
        return self.where(~code.isin(self.codes), "currency '" + code + "' is not accepted")
