# Third-Party Notices

Parts of `musectl` are adapted from or bundle assets from the projects below. Their licence
texts apply to those parts. The rest of `musectl` is licensed under the MIT License; see
[LICENSE](LICENSE).

## Container image

`docker/Dockerfile` describes an image that a user builds locally. The package does not contain
it and the project publishes none. The build downloads the Python base image with its Debian
packages, FFmpeg (a Debian package), uv, and the Chromium builds that Playwright distributes.
Each keeps its own licence. The terms of the Debian packages, FFmpeg included, are in
`/usr/share/doc/<package>/copyright` inside the image.

## muse-mcp

Source: <https://github.com/dtthaison/muse-mcp>

Files that adapt it:

| File | Adapted from |
|---|---|
| `src/musectl/domain/script.py` | `internal/prompt/voice.go`: checks of a speech script |
| `src/musectl/adapters/browser/selectors.py` | `internal/musepage/page.go`: audio capture by pressing Play |
| `tools/inspect/headless_tts_test.py` | `internal/musepage/page.go`: audio capture by pressing Play |

Licence text:

```text
MIT License

Copyright (c) 2026 Son Doan

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## Bricolage Grotesque

Source: <https://github.com/ateliertriay/bricolage>

Bundled files:

- `docs/assets/fonts/bricolage-grotesque-latin.woff2`
- `docs/assets/fonts/bricolage-grotesque-latin-ext.woff2`
- `docs/assets/fonts/OFL.txt`

Licence text:

```text
Copyright 2022 The Bricolage Grotesque Project Authors (https://github.com/ateliertriay/bricolage)

This Font Software is licensed under the SIL Open Font License, Version 1.1.
This license is copied below, and is also available with a FAQ at:
https://scripts.sil.org/OFL


-----------------------------------------------------------
SIL OPEN FONT LICENSE Version 1.1 - 26 February 2007
-----------------------------------------------------------

PREAMBLE
The goals of the Open Font License (OFL) are to stimulate worldwide
development of collaborative font projects, to support the font creation
efforts of academic and linguistic communities, and to provide a free and
open framework in which fonts may be shared and improved in partnership
with others.

The OFL allows the licensed fonts to be used, studied, modified and
redistributed freely as long as they are not sold by themselves. The
fonts, including any derivative works, can be bundled, embedded,
redistributed and/or sold with any software provided that any reserved
names are not used by derivative works. The fonts and derivatives,
however, cannot be released under any other type of license. The
requirement for fonts to remain under this license does not apply
to any document created using the fonts or their derivatives.

DEFINITIONS
"Font Software" refers to the set of files released by the Copyright
Holder(s) under this license and clearly marked as such. This may
include source files, build scripts and documentation.

"Reserved Font Name" refers to any names specified as such after the
copyright statement(s).

"Original Version" refers to the collection of Font Software components as
distributed by the Copyright Holder(s).

"Modified Version" refers to any derivative made by adding to, deleting,
or substituting -- in part or in whole -- any of the components of the
Original Version, by changing formats or by porting the Font Software to a
new environment.

"Author" refers to any designer, engineer, programmer, technical
writer or other person who contributed to the Font Software.

PERMISSION & CONDITIONS
Permission is hereby granted, free of charge, to any person obtaining
a copy of the Font Software, to use, study, copy, merge, embed, modify,
redistribute, and sell modified and unmodified copies of the Font
Software, subject to the following conditions:

1) Neither the Font Software nor any of its individual components,
in Original or Modified Versions, may be sold by itself.

2) Original or Modified Versions of the Font Software may be bundled,
redistributed and/or sold with any software, provided that each copy
contains the above copyright notice and this license. These can be
included either as stand-alone text files, human-readable headers or
in the appropriate machine-readable metadata fields within text or
binary files as long as those fields can be easily viewed by the user.

3) No Modified Version of the Font Software may use the Reserved Font
Name(s) unless explicit written permission is granted by the corresponding
Copyright Holder. This restriction only applies to the primary font name as
presented to the users.

4) The name(s) of the Copyright Holder(s) or the Author(s) of the Font
Software shall not be used to promote, endorse or advertise any
Modified Version, except to acknowledge the contribution(s) of the
Copyright Holder(s) and the Author(s) or with their explicit written
permission.

5) The Font Software, modified or unmodified, in part or in whole,
must be distributed entirely under this license, and must not be
distributed under any other license. The requirement for fonts to
remain under this license does not apply to any document created using
the Font Software.

TERMINATION
This license becomes null and void if any of the above conditions are
not met.

DISCLAIMER
THE FONT SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND,
EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO ANY WARRANTIES OF
MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT
OF COPYRIGHT, PATENT, TRADEMARK, OR OTHER RIGHT. IN NO EVENT SHALL THE
COPYRIGHT HOLDER BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY,
INCLUDING ANY GENERAL, SPECIAL, INDIRECT, INCIDENTAL, OR CONSEQUENTIAL
DAMAGES, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING
FROM, OUT OF THE USE OR INABILITY TO USE THE FONT SOFTWARE OR FROM
OTHER DEALINGS IN THE FONT SOFTWARE.
```

## cryptography

Source: <https://github.com/pyca/cryptography>

Runtime dependency, installed from PyPI and not bundled. It provides X25519, AES-256-GCM and
HMAC-SHA256 to the Noise protocol client in `src/musectl/adapters/noise/`.

Licence: dual-licensed under the Apache License, Version 2.0, or the BSD 3-Clause License
(`Apache-2.0 OR BSD-3-Clause`), at the licensee's choice. The licence texts are distributed
with the package and published at
<https://github.com/pyca/cryptography/blob/main/LICENSE>.

## websockets

Runtime dependency, installed from PyPI and not bundled. It provides the WebSocket transport for the Noise client.

Licence: BSD 3-Clause License (BSD-3-Clause). The licence text is distributed with the package and published at
<https://github.com/python-websockets/websockets/blob/main/LICENSE>.

## Mermaid

Source: <https://github.com/mermaid-js/mermaid>, version 11.17.2, file `dist/mermaid.min.js`

Bundled with the documentation website only, as `website/vendor/mermaid.min.js`; the Python
package does not contain it. It draws the diagrams of the Architecture page.

Licence: MIT License, in `website/vendor/mermaid.LICENSE`.
