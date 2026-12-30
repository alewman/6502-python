<!-- SPDX-License-Identifier: MIT -->
# Notices

6502-python is MIT (see LICENSE). It takes no code from elsewhere. It carries one test file
derived from a permissively licensed source, whose notice is kept here. Every source, its licence
and its verdict are in [docs/provenance.md](docs/provenance.md).

## SingleStepTests/65x02 (MIT)

`tests/sst_extract.txt` is a small part of the corpus (1,955 of its 5,120,000 cases, from the files
`6502/v1/*.json` and `nes6502/v1/*.json` at the pinned revision
`2f6980a2d95757486c7bee24355c360e40e2a224`), rewritten one case a line by
`scripts/derive_vector_extract.py`. It is bundled with the tests, not with the package.

```
MIT License

Copyright (c) 2024 Thomas Harte et al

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
