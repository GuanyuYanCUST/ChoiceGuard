#!/usr/bin/env python3
"""Apply/remove the upstream 0.0.7 reference fix (email.message-based
parse_options_header) to a python-multipart 0.0.6 tree.
Usage: reference_fix.py <multipart/multipart.py> apply|revert"""
import re
import sys
from pathlib import Path

p = Path(sys.argv[1])
s = p.read_text(encoding="utf-8")
mode = sys.argv[2]

FIXED_FUNC = '''def parse_options_header(value):
    """
    Parses a Content-Type header into a value in the following format:
        (content_type, {parameters})
    """
    # Uses email.message.Message to parse the header as described in PEP 594.
    # Ref: https://peps.python.org/pep-0594/#cgi
    if not value:
        return (b'', {})

    # If we are passed bytes, we assume that it conforms to WSGI, encoding in latin-1.
    if isinstance(value, bytes):  # pragma: no cover
        value = value.decode('latin-1')

    # If we have no options, return the string as-is.
    if ";" not in value:
        return (value.lower().strip().encode('latin-1'), {})

    # Split at the first semicolon, to get our value and then options.
    message = Message()
    message['content-type'] = value
    params = message.get_params()
    # If there were no parameters, this would have already returned above
    assert params, 'At least the content type value should be present'
    ctype = params.pop(0)[0].encode('latin-1')
    options = {}
    for param in params:
        key, value = param
        # If the value is a filename, we need to fix a bug on IE6 that sends
        # the full file path instead of the filename.
        if key == 'filename':
            if value[1:3] == ':\\\\' or value[:2] == '\\\\\\\\':
                value = value.split('\\\\')[-1]
        options[key.encode('latin-1')] = value.encode('latin-1')
    return ctype, options
'''

OLD_FUNC_RE = None  # boundary located precisely in apply (see below)

if mode == "apply":
    import re as _re
    start = s.find("def parse_options_header(value):")
    assert start > 0, "old parse_options_header not found"
    m = _re.search(r"^(def |class )", s[start + 10:], _re.M)
    end = start + 10 + m.start()
    s2 = s[:start] + FIXED_FUNC + "\n\n" + s[end:]
    # ensure Message import
    if "from email.message import Message" not in s2:
        s2 = s2.replace("import re\n", "import re\nfrom email.message import Message\n", 1)
elif mode == "revert":
    raise SystemExit("revert via pristine copy (cp) instead")
else:
    raise SystemExit("mode must be apply")

p.write_text(s2, encoding="utf-8")
print("apply ok")
