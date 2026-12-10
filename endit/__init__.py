"""EndIt: the BADbandit assistant. Answers questions about attacks, risk and safety
from the map's own data, and can search the web for new reports.

Providers, in order of preference: local Ollama models (free, private), Claude
(optional, needs an API key), and a built-in rule-based answerer (no model at all).
"""
