"""Agent token helpers and the rules the agent route relies on."""
import inspect

from app.services import agent_auth
from app.routers import agent as agent_router


def test_new_tokens_are_unique_prefixed_and_long():
    a, b = agent_auth.new_token(), agent_auth.new_token()
    assert a != b
    assert a.startswith("rcl_") and len(a) >= 40


def test_hash_is_stable_and_not_the_token():
    t = agent_auth.new_token()
    assert agent_auth.hash_token(t) == agent_auth.hash_token(t)
    assert agent_auth.hash_token(t) != t
    assert len(agent_auth.hash_token(t)) == 64
    assert agent_auth.hash_token(t) != agent_auth.hash_token(agent_auth.new_token())


def test_display_prefix_does_not_reveal_the_token():
    t = agent_auth.new_token()
    p = agent_auth.display_prefix(t)
    assert t.startswith(p) and len(p) < 12


def test_bearer_parsing():
    t = agent_auth.new_token()
    assert agent_auth.bearer_token(f"Bearer {t}") == t
    assert agent_auth.bearer_token(f"bearer {t}") == t
    assert agent_auth.bearer_token(None) is None
    assert agent_auth.bearer_token("") is None
    assert agent_auth.bearer_token(f"Basic {t}") is None
    assert agent_auth.bearer_token(t) is None
    # A normal login JWT must not be accepted as an agent token.
    assert agent_auth.bearer_token("Bearer eyJhbGciOiJIUzI1NiJ9.e30.abc") is None


def test_hashes_match_is_constant_time_compare():
    h = agent_auth.hash_token("rcl_x")
    assert agent_auth.hashes_match(h, h)
    assert not agent_auth.hashes_match(h, agent_auth.hash_token("rcl_y"))


def test_agent_route_never_reads_forward_auth_headers():
    """The agent path is routed around Authentik, so these headers are untrusted there."""
    import ast
    import textwrap
    fn = ast.parse(textwrap.dedent(inspect.getsource(agent_router.get_agent_user))).body[0]
    fn.body = fn.body[1:]  # drop the docstring, which mentions the headers on purpose
    src = ast.unparse(fn)
    assert "Authentik" not in src and "proxy_auth" not in src
    assert "proxy_user_from_headers" not in src
    assert "get_current_user" not in src
    assert "cookies" not in src


def test_agent_upload_route_depends_on_agent_auth_only():
    src = inspect.getsource(agent_router.upload_call)
    assert "get_agent_user" in src
    assert "get_current_user" not in src


def test_token_routes_are_not_under_the_bypass_prefix():
    # Traefik exposes only /api/agent/ without forward-auth. Token management
    # lives at /api/agent-tokens, which must keep requiring a real login.
    from app.main import app
    paths = {r.path for r in app.routes if hasattr(r, "path")}
    assert "/api/agent/calls" in paths
    token_paths = {p for p in paths if p.startswith("/api/agent-tokens")}
    assert token_paths
    assert not any(p.startswith("/api/agent/") for p in token_paths)
