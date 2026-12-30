"""12-30 «키트 결함 50건» 37~39번 — 텔레그램 토큰·XML 비밀번호·주민/카드/전화번호 가림. 값은 모두 실행 중에 이어 붙인 가짜."""
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import redact as r  # noqa: E402

TG = "12345" + "67890:" + "AAH" + "x9Y_" * 8
HIDE = {
    "tg_url": ("https://api.telegram.org/bot" + TG + "/sendMessage", TG[12:]), "tg_env": ("TELEGRAM_BOT_TOKEN=" + TG, TG[12:]),
    "xml": ("<password>hunt er2</password><a>ok</a>", "hunt"), "xml_ns": ("<ns:dbPassword type='x'>hunter2</ns:dbPassword>", "hunter2"),
    "xml_nl": ("<Pwd>\n  hunter2\n</Pwd>", "hunter2"), "rrn": ("주민 900101-1" + "234567 확인", "234567"),
    "card_dash": ("카드 4111-1111-" + "1111-1111", "1111-1111"), "card_plain": ("41111111" + "11111111", "11111111"),
    "phone": ("연락처 010-1234-" + "5678", "5678"), "phone_plain": ("0101234" + "5678", "5678"), "phone_intl": ("+82 10-1234-" + "5678", "5678"),
    "tel": ("02-123-" + "4567", "4567"), "tel_paren": ("02)123-" + "4567", "4567"),
    "phone_josa": ("연락처는010-1234-" + "5678입니다", "5678"), "phone_ro": ("010-1234-" + "5678로 연락", "5678"), "phone_paren": ("(010) 1234-" + "5678", "5678"),
    "phone_82": ("82-10-1234-" + "5678", "5678"), "phone_under": ("tel_010-1234-" + "5678", "5678"), "rrn_josa": ("주민번호 900101-1" + "234567입니다", "234567"),
    "card_josa": ("카드 4111-1111-" + "1111-1111로 결제", "1111-1111"), "xml_cdata": ("<password><![CDATA[hunter2x]]></password>", "hunter2x"),
    "xml_nested": ("<password>abcd9<x/></password>", "abcd9"), "xml_token": ("<accessToken>ab12cd34ef</accessToken>", "ab12cd34ef"),
}
KEEP = ["2026-12-30 09:54:00", "commit f0384567", "1798530638123", "버전 2.1.358", "1234567812345678", "run 20261230110937", "<token/>",
        "<passwordPolicy>strong</passwordPolicy>", "192.168.0.100-1234", "990230-1234567".replace("0230", "1332"), "1.010-1234-5678",
        "a1b2c3d4-0101-4234-8567-123456789012", "pid 25876 rc=0", "<b>password</b>",
        "<maxToken>4096</maxToken>", "<token>IDENTIFIER</token>", "<secret>false</secret>", "<pwd>/home/app</pwd>", "<isPassword>true</isPassword>",
        "run 2026123000000006", "0101234567"]


@pytest.mark.parametrize("n", HIDE)
def test_hidden_and_stable(n):
    text, leak = HIDE[n]
    out = r.mask(text)
    assert leak not in out and "[MASKED]" in out and r.mask(out) == out      # 두 번 가려도 같음


@pytest.mark.parametrize("t", KEEP)
def test_ordinary_numbers_and_tags_stay(t):
    assert r.mask(t) == t


def test_xml_neighbours_stay():
    assert r.mask("<user>kim</user><password>x1y2</password><host>db1</host>") == "<user>kim</user><password>[MASKED]</password><host>db1</host>"


@pytest.mark.parametrize("s", ["<password " * 4000, "<password>" * 4000, "0" * 60000, "4111-" * 12000, "900101-" * 9000, "a.b-" * 15000 + "token>"], ids=["attr", "tag", "zeros", "card", "birth", "name"])
def test_long_input_is_fast(s):
    t0 = time.process_time()
    r._mask_personal(s)
    assert time.process_time() - t0 < 1.0
