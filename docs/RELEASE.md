# Releasing

The author makes every release by hand: the repository's visibility, the Zenodo records and the tags are never changed by a script or an assistant. These are the steps for v1.0.0; later versions repeat steps 3 to 6.

## Record of v1.0.0 (2026-12-19)

Done by the author on 2026-12-19; the identifiers were recorded in the repository the same day. A tick marks a step whose result can be seen on the public records; the checks on Zenodo were read from the software record's DataCite and Zenodo API metadata the same day.

- [x] Step 2: the repository is public (https://github.com/SpaceEngineerSS/golge).
- [x] Step 3: the Zenodo integration is on, and Zenodo archived the release. **Checked:** Zenodo took the record's metadata from `.zenodo.json`. The record's description carries the AI-use sentence and its related identifier is the repository with relation `isSupplementTo`, which only `.zenodo.json` holds; the creator carries the ORCID and the affiliation.
- [x] Step 4: tag `v1.0.0` at commit `4a15e15`, and the GitHub release v1.0.0 is published. The Zenodo record gives its version as `v1.0.0`, published 2026-12-19.
- [x] Step 5: the DOIs. Software, version 1.0.0: [10.5281/zenodo.25426526](https://doi.org/10.5281/zenodo.25426526). Software, every version (concept DOI): [10.5281/zenodo.25426525](https://doi.org/10.5281/zenodo.25426525). Both resolve. They are in `CITATION.cff` (`doi` is the concept DOI; `identifiers` lists all three DOIs), `paper/release.toml`, the README (badge and "How to cite") and the papers' references. This commit changes no code and gets no release of its own.
- [x] Step 6: the survey paper, published on Zenodo on 2026-12-19 (https://zenodo.org/records/25426569). DOI of this version: [10.5281/zenodo.25426569](https://doi.org/10.5281/zenodo.25426569); concept DOI, every version: [10.5281/zenodo.25426568](https://doi.org/10.5281/zenodo.25426568). Both resolve. **Checked on the record** (Zenodo API, 2026-12-19): resource type Publication, subtype Preprint; licence CC BY 4.0; related work 10.5281/zenodo.25426526 (software) with relation "is supplemented by" (`isSupplementedBy`), which settles 6.4; title as the paper's. The record's version field is empty, so this is its first version. One file, `golge.pdf`, 766,213 bytes, md5 `3d66a417e9b50c65cee5fe1f126554ee`, 16 pages. It is the build of `paper/golge.pdf` from commit `e515336`'s sources, sha256 `f02834d4236023165bf01742c21c58712fc5d2bcd6f5b3ab1d38e12622e09e18`. `.zenodo.json` names the paper with relation `isDocumentedBy`, which future software versions will carry.
- [x] Step 7: version 2 of the survey paper, published on Zenodo on 2026-12-20 (https://zenodo.org/records/25448886). DOI of this version: [10.5281/zenodo.25448886](https://doi.org/10.5281/zenodo.25448886), under the same concept DOI, [10.5281/zenodo.25426568](https://doi.org/10.5281/zenodo.25426568). **Checked on the record** (Zenodo API, 2026-12-20): version "v2"; resource type Publication, subtype Preprint; licence CC BY 4.0; related work 10.5281/zenodo.25426526 (software) with relation `isSupplementedBy`. One file, `golge.pdf`, 913,904 bytes, md5 `271289e904bbb65ca49f81571cacd6f2`, 26 pages: the build of `paper/golge.pdf` from commit `e41befc`'s sources, sha256 `79d7a08933ab3068249df751b7c353a0d64c8fe06077f584ab65fd218fb6730b`. It carries the corrections of the four reviews and the final checks (`docs/reports/p3-review-*-2026-12-*.md`). The description of version 1 (10.5281/zenodo.25426569) now begins with a note that version 2 supersedes it and names the errors it corrects. `CITATION.cff` and the README list both versions.

## 1. Before the repository becomes public

- `main` is clean, CI passed on its last manual run (Actions, "CI", "Run workflow"), and `CHANGELOG.md` describes the release.
- The version is the same in `pyproject.toml`, `uv.lock` (the `golge` entry), `CITATION.cff` and `CHANGELOG.md`.
- Nothing private is in the tree or the history (the audit of 2026-12-19 is in the supervision log).

## 2. Make the repository public

GitHub, Settings, General, "Danger Zone", "Change repository visibility". Zenodo can only archive public repositories: "Zenodo can only access public repositories, so make sure the repository you want to archive is public" (GitHub Docs, [Referencing and citing content](https://docs.github.com/en/repositories/archiving-a-github-repository/referencing-and-citing-content), read 2026-12-19).

## 3. Turn on the Zenodo integration

From the same GitHub page:

1. Open the Zenodo login page and choose "Log in with GitHub".
2. Review the access permissions and choose "Authorize zenodo".
3. Open https://zenodo.org/account/settings/github/.
4. Toggle the switch next to `SpaceEngineerSS/golge` to On.

"Zenodo archives your repository and issues a new DOI each time you create a new GitHub release." Turn the switch on before publishing the release. Zenodo's own help pages on the integration could not be read on 2026-12-19. For v1.0.0 the record shows that Zenodo read `.zenodo.json`, not `CITATION.cff` (record above); keep the two consistent.

## 4. Tag and release

```bash
git switch main
git pull
git tag -a v1.0.0 -m "GÖLGE 1.0.0"
git push origin v1.0.0
```

On GitHub, Releases, "Draft a new release", choose the tag `v1.0.0`, use the `1.0.0` section of `CHANGELOG.md` as the notes, and publish.

## 5. Record the DOI

Zenodo shows the new record and its DOI. Put the DOI into:

- `CITATION.cff`: a line `doi: <DOI>` after `license:`;
- `paper/release.toml`: `software_doi = "<DOI>"` (the paper's data and code availability section reads it);
- `README.md`: the "How to cite" section.

Commit these as "Record the Zenodo DOI of v1.0.0" and push. They change no code, so no new release is needed.

## 6. The paper as its own record

1. Build the PDF: `make -C paper` (or `make -C paper pdf` from the committed numbers and figures). It is written to `paper/golge.pdf`.

   **The research note is not built or shipped** (decided 2026-12-20). `paper/rnaas.tex` stays in the repository as it is, but it is behind the survey paper: it still reports one candidate and the first version's framing, and it will probably not be submitted. Build only the survey paper, `make -C paper golge.pdf`; `make -C paper pdf` would also build `paper/rnaas.pdf`, which is not uploaded anywhere.
2. On Zenodo, "New upload" (the plus icon in the header). Upload `paper/golge.pdf`.
3. Resource type: Publication, with the preprint subtype if the form offers it. Fill in title, author and licence as in the paper.
4. Under related works, link the software DOI of step 5. Zenodo's page on related identifiers could not be read on 2026-12-19; choose the relation the form offers for "is supplemented by" the software.
5. Reserve the DOI ("Get a DOI now!") before publishing if the PDF should carry it, put it into `paper/release.toml` as `paper_doi`, rebuild, upload the rebuilt PDF, then publish.
