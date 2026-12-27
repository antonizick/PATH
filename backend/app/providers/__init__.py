"""LLM provider layer.

A thin abstraction over model providers (local Ollama, AWS Bedrock). The
runtime router (``router.py``) maps logical roles → (provider, model) and every
call site keeps passing only a *role*; ``ollama_client`` is a back-compat shim
over this package.
"""
