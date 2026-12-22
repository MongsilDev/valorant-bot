def test_breadcrumb_hides_interaction_token_and_query(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)  # import할 때 .env를 읽어 실제 Sentry에 연결하지 않게
    monkeypatch.delenv("SENTRY_DSN", raising=False)
    import main_bot
    clean = main_bot._sentry_before_breadcrumb
    crumb = {"data": {"url": "https://discord.com/api/v10/webhooks/1/SECRET/messages/@original",
                      "http.query": "gameName=SECRET", "method": "POST"}}
    assert clean(crumb, {})["data"] == {
        "method": "POST",
        "url": "https://discord.com/api/v10/webhooks/1/[token]/messages/@original"}
    crumb = {"data": {"url": "https://x.example/interactions/1/SECRET/callback?a=SECRET"}}
    assert "SECRET" not in str(clean(crumb, {}))
    assert clean({"message": "m"}, {}) == {"message": "m"}
