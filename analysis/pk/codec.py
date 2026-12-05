"""결과 코드: 끝 화면에 보여 주는 문자열. 자동 저장이 실패해도 핵심 기록을 복구할 수 있다.

담는 내용
    바이트 0      버전. 1 = 판 기록이 든 코드, 2 = 판 기록 없이 총 골 수만 든 코드
    바이트 1~5    참여자 ID(8글자 = 40비트)
    바이트 6      표시 비트: 1 완료, 2 재동의, 4 "골키퍼가 달라졌다" 예, 8·16·32 "읽는다고 느꼈나" 1~7(0 = 없음),
                  64 개발 모드, 128 판 기록 포함
    바이트 7      쿼터 수
    바이트 8      쿼터당 판수
    (버전 1, 판 기록 포함) 슛 방향 비트열, 골키퍼 방향 비트열 (판 순서대로, 1 = 오른쪽, 8판씩 한 바이트)
    (버전 2) 본 경기에서 넣은 골의 합계 2바이트. 자료 사용에 동의하지 않은 사람의 코드다. 판 기록은 담지 않고,
             보상(참여 보상 + 골 1개당)을 계산할 수 있게 총 골 수만 남긴다.
    마지막 4바이트 검사값(CRC32). 코드가 잘리거나 글자가 바뀌면 여기서 걸린다.

글자는 헷갈리는 것(0/O, 1/I)을 뺀 32가지만 쓴다. 600판이면 261글자, 판 기록이 없는 코드(버전 2)는 24글자다.
게임 1.2.1까지는 판 기록이 없는 코드가 버전 1(골 수 없음, 21글자)이었다. 그 코드도 읽는다.
"""

import zlib

ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
LETTERS = ALPHABET[:24]          # ID 첫 글자는 글자만(스프레드시트가 숫자로 바꾸지 못하게)
VERSION = 1                      # 판 기록이 든 코드
VERSION_TOTAL = 2                # 판 기록 없이 총 골 수만 든 코드
PID_LENGTH = 8

FLAG_COMPLETED = 1
FLAG_RECONSENT = 2
FLAG_CHANGED = 4
FLAG_READ_SHIFT = 3
FLAG_DEV = 64
FLAG_HAS_DATA = 128


def is_valid_pid(pid):
    return (len(pid) == PID_LENGTH and pid[0] in LETTERS and all(ch in ALPHABET for ch in pid))


def pid_to_bytes(pid):
    if not is_valid_pid(pid):
        raise ValueError("참여자 ID 형식이 아닙니다: %r" % (pid,))
    value = 0
    for ch in pid:
        value = value * 32 + ALPHABET.index(ch)
    return value.to_bytes(5, "big")


def bytes_to_pid(data):
    value = int.from_bytes(data, "big")
    chars = []
    for _ in range(PID_LENGTH):
        chars.append(ALPHABET[value % 32])
        value //= 32
    return "".join(reversed(chars))


def pack_bits(bits):
    out = bytearray((len(bits) + 7) // 8)
    for i, b in enumerate(bits):
        if b:
            out[i >> 3] |= 0x80 >> (i & 7)
    return bytes(out)


def unpack_bits(data, n):
    return [(data[i >> 3] >> (7 - (i & 7))) & 1 for i in range(n)]


def b32encode(data):
    chars = []
    acc = 0
    nbits = 0
    for byte in data:
        acc = (acc << 8) | byte
        nbits += 8
        while nbits >= 5:
            nbits -= 5
            chars.append(ALPHABET[(acc >> nbits) & 31])
        acc &= (1 << nbits) - 1
    if nbits:
        chars.append(ALPHABET[(acc << (5 - nbits)) & 31])
    return "".join(chars)


def b32decode(text, strict=True):
    acc = 0
    nbits = 0
    out = bytearray()
    for ch in text:
        acc = (acc << 5) | ALPHABET.index(ch)
        nbits += 5
        if nbits >= 8:
            nbits -= 8
            out.append((acc >> nbits) & 0xFF)
            acc &= (1 << nbits) - 1
    if acc and strict:
        raise ValueError("코드 끝부분이 올바르지 않습니다")
    return bytes(out)


def code_length(n_quarters, n_per_quarter, has_data=True, with_total=True):
    """결과 코드의 글자 수. 판 기록이 없는 코드는 총 골 수가 든 것(버전 2)이 기본이고, with_total=False면 예전 것."""
    if has_data:
        extra = 2 * ((n_quarters * n_per_quarter + 7) // 8)
    else:
        extra = 2 if with_total else 0
    return ((9 + extra + 4) * 8 + 4) // 5


def encode_code(pid, shots, keepers, n_quarters, n_per_quarter, completed=True, reconsent=True,
                changed=False, read=0, dev=False, include_data=True, goals=None):
    """결과 코드를 만든다. shots/keepers는 0/1 목록(판 순서대로).

    include_data=False면 판 기록을 담지 않는다. 이때 goals(본 경기에서 넣은 골의 합계)를 주면 그 수만 담은
    버전 2 코드가 되고, 주지 않으면 예전 모양(버전 1, 골 수 없음)이 된다.
    """
    total = n_quarters * n_per_quarter
    if not (0 < n_quarters <= 255 and 0 < n_per_quarter <= 255):
        raise ValueError("쿼터 수와 쿼터당 판수는 1~255여야 합니다")
    if not 0 <= read <= 7:
        raise ValueError("read는 0~7이어야 합니다")
    flags = 0
    if completed:
        flags |= FLAG_COMPLETED
    if reconsent:
        flags |= FLAG_RECONSENT
    if changed:
        flags |= FLAG_CHANGED
    flags |= read << FLAG_READ_SHIFT
    if dev:
        flags |= FLAG_DEV
    with_total = not include_data and goals is not None
    if with_total and not 0 <= goals <= total:
        raise ValueError("골 수는 0~%d이어야 합니다" % total)
    body = bytearray([VERSION_TOTAL if with_total else VERSION]) + pid_to_bytes(pid)
    if include_data:
        if len(shots) != total or len(keepers) != total:
            raise ValueError("판 기록 길이가 %d이 아닙니다" % total)
        flags |= FLAG_HAS_DATA
    body += bytes([flags, n_quarters, n_per_quarter])
    if include_data:
        body += pack_bits(shots) + pack_bits(keepers)
    elif with_total:
        body += goals.to_bytes(2, "big")
    body += zlib.crc32(bytes(body)).to_bytes(4, "big")
    return b32encode(bytes(body))


def clean_code(text):
    """복사·붙여넣기 때 끼어든 공백, 줄바꿈, 따옴표 등을 걷어낸다."""
    return "".join(ch for ch in text.upper() if ch in ALPHABET)


def decode_code(text):
    """결과 코드를 풀어 dict로 돌려준다. 손상된 코드는 ValueError."""
    cleaned = clean_code(text)
    if len(cleaned) < 21:
        raise ValueError("코드가 너무 짧습니다(%d글자). 전체를 복사했는지 확인하세요." % len(cleaned))
    try:
        raw = b32decode(cleaned)
    except ValueError:
        raise ValueError("코드가 잘렸거나 글자가 바뀌었습니다(끝부분 오류).")
    if len(raw) < 13:
        raise ValueError("코드가 너무 짧습니다.")
    body, crc = raw[:-4], int.from_bytes(raw[-4:], "big")
    if zlib.crc32(body) != crc:
        raise ValueError("검사값이 맞지 않습니다. 코드가 잘렸거나 글자가 바뀌었습니다.")
    version = body[0]
    if version not in (VERSION, VERSION_TOTAL):
        raise ValueError("지원하지 않는 코드 버전입니다: %d" % version)
    pid = bytes_to_pid(body[1:6])
    flags, n_quarters, n_per_quarter = body[6], body[7], body[8]
    total = n_quarters * n_per_quarter
    has_data = bool(flags & FLAG_HAS_DATA)
    shots = keepers = goals = None
    if version == VERSION_TOTAL:
        if has_data or len(body) != 11:
            raise ValueError("코드 길이가 맞지 않습니다.")
        goals = int.from_bytes(body[9:11], "big")
        if goals > total:
            raise ValueError("코드에 든 골 수가 판수보다 많습니다.")
    elif has_data:
        nbytes = (total + 7) // 8
        if len(body) != 9 + 2 * nbytes:
            raise ValueError("코드 길이가 판수와 맞지 않습니다.")
        shots = unpack_bits(body[9:9 + nbytes], total)
        keepers = unpack_bits(body[9 + nbytes:9 + 2 * nbytes], total)
        goals = sum(1 for shot, keeper in zip(shots, keepers) if shot != keeper)
    elif len(body) != 9:
        raise ValueError("코드 길이가 맞지 않습니다.")
    return {
        "pid": pid,
        "version": version,
        "goals": goals,               # 본 경기에서 넣은 골의 합계(예전의 판 기록 없는 코드에서는 None)
        "completed": bool(flags & FLAG_COMPLETED),
        "reconsent": bool(flags & FLAG_RECONSENT),
        "changed": bool(flags & FLAG_CHANGED),
        "read": (flags >> FLAG_READ_SHIFT) & 7,
        "dev": bool(flags & FLAG_DEV),
        "has_data": has_data,
        "n_quarters": n_quarters,
        "n_per_quarter": n_per_quarter,
        "shots": shots,
        "keepers": keepers,
    }


def find_codes(text):
    """글 속에 섞여 있는 결과 코드를 모두 찾아 [(코드, 풀린 내용)]으로 돌려준다.

    카톡 대화를 통째로 붙여 넣은 글이어도 된다. 코드 앞뒤에 다른 글자가 붙었거나 코드가 여러 줄로
    나뉘어 있어도 찾는다(코드 한가운데에 다른 글자가 끼어든 경우만 못 찾는다). 검사값(CRC32)이 맞는
    것만 코드로 인정하므로 엉뚱한 글자가 코드로 읽힐 일은 사실상 없다.
    """
    cleaned = clean_code(text)
    found = []
    seen = set()
    i = 0
    while i + 21 <= len(cleaned):
        if cleaned[i] == ALPHABET[0] and i + 15 <= len(cleaned):      # 버전 1과 2는 항상 A로 시작한다
            head = b32decode(cleaned[i:i + 15], strict=False)
            if head[0] in (VERSION, VERSION_TOTAL) and head[7] and head[8]:
                length = code_length(head[7], head[8], bool(head[6] & FLAG_HAS_DATA), head[0] == VERSION_TOTAL)
                candidate = cleaned[i:i + length]
                if len(candidate) == length:
                    try:
                        decoded = decode_code(candidate)
                    except ValueError:
                        decoded = None
                    if decoded:
                        if candidate not in seen:
                            seen.add(candidate)
                            found.append((candidate, decoded))
                        i += length
                        continue
        i += 1
    return found


def unreadable_lines(text, found):
    """코드처럼 생겼는데(글자가 충분히 긴데) 풀리지 않은 줄들. 잘렸거나 글자가 바뀐 코드를 알려 주려는 것."""
    codes = [code for code, _ in found]
    bad = []
    for line in text.splitlines():
        c = clean_code(line)
        if len(c) < 21 or line.lstrip().startswith("#"):
            continue
        if any(code in c or c in code for code in codes):
            continue
        letters = sum(1 for ch in line if not ch.isspace())
        if len(c) >= 0.9 * letters:                 # 거의 코드 글자로만 된 줄
            bad.append(line.strip())
    return bad
