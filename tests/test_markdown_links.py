from scripts.check_markdown_links import link_target, violations


def test_relative_root_and_historical_line_links_resolve(tmp_path):
    docs = tmp_path / 'docs'
    docs.mkdir()
    source = tmp_path / 'source.py'
    source.write_text('pass\n')
    page = docs / 'current.md'
    page.write_text(f'[relative](../source.py) [root](/source.py) [historic]({source}:1)\n')
    assert violations(tmp_path) == []
    assert link_target(tmp_path, page, str(source) + ':1') == source
    page.write_text('[missing](missing.py:1)\n')
    assert violations(tmp_path) == ['docs/current.md:1: missing missing.py:1']


def test_external_workspace_citations_do_not_require_a_sibling_checkout(tmp_path):
    page = tmp_path / 'history.md'
    page.write_text('[external](/home/another-checkout/source.rs:42)\n')
    assert violations(tmp_path) == []
    page.write_text(f'[local]({tmp_path}/missing.py:42)\n')
    assert violations(tmp_path) == [f'history.md:1: missing {tmp_path}/missing.py:42']
