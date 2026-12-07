from email_segmenter.lines import html_to_lines, html_to_lines_with_quotes, text_to_lines


def test_inline_text_stays_on_its_line():
    html = "<div><b>De :</b> Jeanne Martin &lt;jeanne@exemple.test&gt;</div><div>Bonjour,</div>"
    assert html_to_lines(html) == ["De : Jeanne Martin <jeanne@exemple.test>", "Bonjour,"]


def test_br_and_blocks_cut_lines_and_blank_lines_merge():
    html = "<p>Bonjour,</p><p><br><br></p><p>Merci<br>Cordialement</p>"
    assert html_to_lines(html) == ["Bonjour,", "", "Merci", "Cordialement"]


def test_no_marker_in_text_and_quote_start_is_reported():
    html = "<div>Merci.</div><blockquote><div>Bonjour,</div><div>Le devis ?</div></blockquote>"
    lines, quotes = html_to_lines_with_quotes(html)
    assert lines == ["Merci.", "Bonjour,", "Le devis ?"]
    assert quotes == [1]


def test_scripts_styles_images_and_comments_are_dropped():
    html = "<style>p{color:red}</style><!-- note --><p>Texte<img alt='logo'></p><script>x()</script>"
    assert html_to_lines(html) == ["Texte"]


def test_table_cells_share_a_line():
    assert html_to_lines("<table><tr><td>Réf</td><td>42</td></tr></table>") == ["Réf 42"]


def test_text_to_lines():
    assert text_to_lines("\r\nBonjour,\r\n\r\n\r\n  Merci  \r\n") == ["Bonjour,", "", "Merci"]
