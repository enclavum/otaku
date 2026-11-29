"""The shared crypto primitives: they hold no keys and take no
decisions; the two planes (`encryption.data`, `encryption.keys`) are
the package's surface, and nothing outside it imports from here."""
