#!/usr/bin/env python3
"""Niveau 2 : scan de relecture assistée des chapitres de traduction.

Par défaut, repère des points à vérifier manuellement (ne corrige RIEN) :
  - équilibre et typographie des guillemets « ~ » par chapitre
  - bascule vouvoiement/tutoiement au sein d'un même fragment de dialogue
  - anglicismes / traductions littérales (dictionnaire)
  - mots de registre récurrents (ok/ouais/oui/ah/oh...) pour harmoniser
  - termes récurrents rendus de manières différentes (cohérence de vocabulaire)
  - élision tronquée devant un H non aspiré (ex. "de Hermione")

Avec --fix, applique en plus des corrections mécaniques et sûres (élision,
espaces insécables avant ? ! ;, espace après « et avant », espaces en fin de
ligne). Par défaut --fix affiche seulement le diff ; ajouter --write pour
modifier les fichiers. Les règles activables se règlent dans la clé "fixes"
de scan-translation.json.

Usage:
  python3 scan_translation.py                     # chapitres 65..122 (défaut)
  python3 scan_translation.py 70 80               # chapitres 70..80
  python3 scan_translation.py --all               # tous les chapitres
  python3 scan_translation.py --chapters 65,67,90 # liste explicite
  python3 scan_translation.py --fix 65 85         # montre le diff des corrections
  python3 scan_translation.py --fix --write 65 85 # applique les corrections

La liste des chapitres est lue depuis hpmor.tex (même approche que
check-chapters.py). Les lignes commençant par '%' sont ignorées.
"""

import copy
import difflib
import json
import re
import sys

CONFIG_FILE = "scan-translation.json"

# --- configuration par défaut (surchargée par scan-translation.json) ---

DEFAULTS = {
    "checks": {
        "guillemets_balance": True,
        "vouvoiement": True,
        "anglicismes": True,
        "register_words": True,
        "elision_h": True,
    },
    "vouvoiement": {
        "vous_form": [
            r"\bvous\b", r"\bvos\b", r"\bvotre\b", r"\bvôtre\b",
            r"\bvôtres\b", r"\bavez\b", r"\bêtes\b", r"\bétiez\b",
        ],
        "tu_form": [
            r"\btu\b", r"\btoi\b", r"\bte\b", r"\bton\b",
            r"\bta\b", r"\btes\b", r"\btien\b", r"\btienne\b",
        ],
    },
    # mots d'emprunt/en anglais à vérifier (anglicismes typiques)
    "anglicismes": {
        r"\bVraiment\b(?=\s+[?!])": "question rhétorique anglaise 'Really?'",
        r"\бещё\b": "placeholder",
    },
    # règles mécaniques appliquées par --fix (voir apply_fixes)
    "fixes": {
        "elision_h": True,
        "nbsp_before_punctuation": True,
        "guillemet_nbsp": True,
        "trailing_whitespace": True,
        "double_space": False,
        "dialogue_dash": True,
        "auxiliary_participle": True,
        "mangemort_plural": True,
        "common_typos": True,
    },
}


def load_config(path: str) -> dict:
    cfg = copy.deepcopy(DEFAULTS)
    try:
        with open(path, "r", encoding="utf-8") as fh:
            user = json.load(fh)
    except FileNotFoundError:
        return cfg
    # merge top-level keys
    if "checks" in user:
        cfg["checks"].update(user["checks"])
    if "vouvoiement" in user:
        cfg["vouvoiement"].update(user["vouvoiement"])
    if "elision_h_terms" in user:
        cfg["elision_h_terms"] = user["elision_h_terms"]
    if "register_words" in user:
        cfg["register_words"] = user["register_words"]
    if "anglicismes" in user:
        merged = dict(cfg["anglicismes"])
        merged.update(user["anglicismes"])
        cfg["anglicismes"] = merged
    if "fixes" in user:
        cfg["fixes"].update(user["fixes"])
    return cfg


def get_chapter_files() -> list:
    """Retourne la liste (ordre) des fichiers de chapitres depuis hpmor.tex."""
    files = []
    with open("hpmor.tex", "r", encoding="utf-8") as fh:
        for line in fh:
            if line.startswith("\\include{chapters/"):
                m = re.search(r"\\include\{(chapters/.+?)\}", line)
                if m:
                    files.append(m.group(1) + ".tex")
    return files


def chapter_number(fname: str) -> int:
    m = re.search(r"(\d{3})\.tex$", fname)
    return int(m.group(1)) if m else -1


def filter_files(files: list, cfg: dict, args) -> list:
    if getattr(args, "all", False):
        return files
    lo, hi = cfg.get("chapter_range", [65, 122])
    if getattr(args, "lo", None) is not None:
        lo = args.lo
        hi = args.hi
    if getattr(args, "chapters", None) is not None:
        wanted = set(args.chapters)
        return [f for f in files if chapter_number(f) in wanted]
    return [f for f in files if lo <= chapter_number(f) <= hi]


COMPILED = {}


def compile_regexes(cfg: dict):
    if COMPILED:
        return COMPILED
    v = cfg["vouvoiement"]
    COMPILED["vous"] = [re.compile(p) for p in v["vous_form"]]
    COMPILED["tu"] = [re.compile(p) for p in v["tu_form"]]
    COMPILED["anglicismes"] = [
        (re.compile(p), msg) for p, msg in cfg["anglicismes"].items()
    ]
    return COMPILED


def strip_comments(text: str) -> str:
    """Supprime les lignes de commentaire LaTeX et les artefact .aux."""
    lines = []
    for line in text.splitlines():
        if line.startswith("%"):
            continue
        # enlève les commentaires en fin de ligne LaTeX
        line = re.sub(r"(?<!\\)%.*$", "", line)
        lines.append(line)
    return "\n".join(lines)


# --- mode --fix : corrections mécaniques et sûres -------------------------
#
# Contrairement aux vérifications (lecture seule), ces règles transforment le
# texte. Elles ne touchent ni les lignes de commentaire ni la partie après un
# « % » non échappé. Par défaut, --fix ne fait qu'afficher le diff ; il faut
# --write pour modifier les fichiers.


def split_inline_comment(line: str):
    """Sépare (code, commentaire) sur le premier % non échappé."""
    for i, ch in enumerate(line):
        if ch != "%":
            continue
        bs = 0
        j = i - 1
        while j >= 0 and line[j] == "\\":
            bs += 1
            j -= 1
        if bs % 2 == 0:
            return line[:i], line[i:]
    return line, ""


def build_fix_rules(cfg: dict) -> list:
    """Construit la liste (nom, regex, remplacement) des règles --fix."""
    rules = []
    fx = cfg.get("fixes", {})
    for term in cfg.get("elision_h_terms", ["Hermione"]):
        if fx.get("elision_h"):
            rules.append((
                "elision_h",
                re.compile(r"\bde\s+(" + re.escape(term) + r")\b"),
                r"d'\1",
            ))
    if fx.get("guillemet_nbsp"):
        rules.append(("guillemet_nbsp", re.compile(r"«[~ ]+"), "«~"))
        rules.append(("guillemet_nbsp", re.compile(r"[~ ]+»"), "~»"))
    if fx.get("nbsp_before_punctuation"):
        # espace simple (donc pas déjà insécable) avant ? ! ; — mais pas :
        # qui est trop fréquent dans les URL et les options LaTeX.
        rules.append((
            "nbsp_before_punctuation",
            re.compile(r"(?<=[^\s~]) ([?!;])"),
            r"~\1",
        ))
    if fx.get("double_space"):
        rules.append((
            "double_space",
            re.compile(r"(?<=\S) {2,}(?=\S)"),
            " ",
        ))
    if fx.get("dialogue_dash"):
        rules.append(("dialogue_dash_missing", re.compile(r"^---(?=\S)"), "--- "))
        rules.append(("dialogue_dash_multi", re.compile(r"^--- {2,}"), "--- "))
    if fx.get("auxiliary_participle"):
        aux = r"\b(n'|qu')?(a|avait|avaient|ont|as|ai|avez|avons)"
        rules.append((
            "eu_cesse",
            re.compile(aux + r"\s+eu\s+cesse\s+de\b"),
            r"\1\2 eu de cesse de",
        ))
        rules.append((
            "cesse",
            re.compile(aux + r"\s+cesse\b"),
            r"\1\2 cessé",
        ))
        rules.append((
            "rit",
            re.compile(aux + r"\s+rit\b"),
            r"\1\2 ri",
        ))
        rules.append((
            "eut",
            re.compile(aux + r"\s+eut\b"),
            r"\1\2 eu",
        ))
    if fx.get("mangemort_plural"):
        rules.append((
            "mangemort_det",
            re.compile(
                r"\b(les|des|aux|ces|mes|tes|ses|nos|vos|leurs|plusieurs|quelques|autres)"
                r"\s+Mangemort\b"
            ),
            r"\1 Mangemorts",
        ))
        rules.append((
            "mangemort_verb",
            re.compile(r"\bMangemort\b(?=\s+(?:ont|avaient|étaient|sont|envoyés))"),
            "Mangemorts",
        ))
        rules.append((
            "mangemort_de",
            re.compile(r"\b(de)\s+Mangemort\b(?=\s+(?:avaient|ont|étaient|sont))"),
            r"\1 Mangemorts",
        ))
    if fx.get("common_typos"):
        rules.extend([
            ("est_ce_que", re.compile(
                r"((?:^|[.!?]\s+|«~|« |---\s+|--\s+))est ce que"
            ), r"\1est-ce que"),
            ("quand_a", re.compile(r"\bquand\s+à\b"), "quant à"),
            ("peut_importe", re.compile(r"\bPeut\s+importe\b"), "Peu importe"),
            ("peut_importe", re.compile(r"\bpeut\s+importe\b"), "peu importe"),
            ("voir_meme", re.compile(r"\bvoir\s+même\b"), "voire même"),
            ("legèlement", re.compile(r"\blégèlement\b"), "légèrement"),
            ("differencee", re.compile(r"\bdifférencee\b"), "différence"),
            ("vuede", re.compile(r"\bvuede\b"), "vue de"),
            ("quelqu_un_chose", re.compile(r"\bquelqu['’]un chose\b"), "quelque chose"),
            ("lune_une_contre", re.compile(r"\bl'une une contre\b"), "l'une contre"),
            ("meme_en_en", re.compile(r"\bmême en en parlant\b"), "même en parlant"),
            ("grattes_ciels", re.compile(r"\bgrattes-ciels\b"), "gratte-ciels"),
            ("demie_heure", re.compile(r"\bdemie-heure\b"), "demi-heure"),
            ("tous_faces_a", re.compile(r"\btous faces à\b"), "tous face à"),
        ])
    return rules


def fix_text(text: str, rules: list, trailing: bool = True):
    """Retourne (texte_corrigé, nombre_de_lignes_modifiées)."""
    out_lines = []
    changed = 0
    for raw in text.splitlines(keepends=True):
        if raw.endswith("\n"):
            line, nl = raw[:-1], "\n"
        else:
            line, nl = raw, ""
        orig = line
        if line.startswith("%"):
            new = line
        else:
            code, comment = split_inline_comment(line)
            for _name, rx, repl in rules:
                code = rx.sub(repl, code)
            new = code + comment
        if trailing:
            new = re.sub(r"[ \t]+$", "", new)
        if new != orig:
            changed += 1
        out_lines.append(new + nl)
    return "".join(out_lines), changed


def apply_fixes(fname: str, cfg: dict, write: bool = False,
                show_diff: bool = True) -> int:
    """Applique les règles --fix à un fichier ; retourne le nb de lignes."""
    with open(fname, "r", encoding="utf-8") as fh:
        original = fh.read()
    rules = build_fix_rules(cfg)
    fixed, changed = fix_text(
        original, rules,
        trailing=cfg.get("fixes", {}).get("trailing_whitespace", True),
    )
    if changed == 0:
        return 0
    if show_diff:
        for d in difflib.unified_diff(
            original.splitlines(keepends=True),
            fixed.splitlines(keepends=True),
            fromfile=fname, tofile=fname + " (corrigé)",
        ):
            sys.stdout.write(d)
    if write:
        with open(fname, "w", encoding="utf-8") as fh:
            fh.write(fixed)
    return changed


def extract_quotes(text: str) -> list:
    """Extrait les fragments de dialogue « ~ ... ~ »."""
    return re.findall(r"«~(.+?)~»", text, flags=re.S)


def strip_latex_macros(s: str) -> str:
    r"""Retire \emph{...}, \parsel{...}, etc. pour analyse du texte pur."""
    s = re.sub(r"\\(?:emph|shout|scream|parsel|abbrev)\{([^{}]*)\}", r"\1", s)
    s = re.sub(r"\\(?:emph|shout|scream|parsel)\{", "", s)
    s = s.replace("~", " ").replace("\\,", " ").replace("\\ ", " ")
    return s


def check_guillemets(text: str, cfg: dict) -> list:
    findings = []
    n_open = len(re.findall(r"«~|«\s", text))
    n_close = len(re.findall(r"~»|\s»", text))
    # comptage plus fiable: guillemets en tout genre
    n_lo = text.count("«")
    n_hi = text.count("»")
    n_la = text.count("<<")
    n_ra = text.count(">>")
    if n_lo != n_hi:
        findings.append(
            f"guillemets déséquilibrés: {n_lo} '«' vs {n_hi} '»'"
        )
    if n_la or n_ra:
        findings.append(f"guillemets LaTeX << >> restants: {n_la} << / {n_ra} >>")
    # espace insécable avant fermante / après ouvrante
    bad_open = re.findall(r"«[^~]", text)
    bad_close = re.findall(r"[^~]»", text)
    # on garde seulement quelques exemples représentatifs
    if bad_open:
        ex = "".join(bad_open[:3])
        findings.append(f"'{ex}' '«' suivi directement d'un caractère (esp. insécable attendu)")
    if bad_close:
        ex = "".join(bad_close[:3])
        findings.append(f"'{ex}' '»' précédé directement d'un caractère (esp. insécable attendu)")
    return findings


def check_vouvoiement(text: str, cfg: dict) -> list:
    c = compile_regexes(cfg)
    findings = []
    for frag in extract_quotes(text):
        # un fragment contenant un changement de locuteur mélange des
        # vouvoiements différents : ne pas le signaler (hors sujet)
        if re.search(r"\n\s*---\s", frag) or "---" in frag:
            continue
        clean = strip_latex_macros(frag)
        vn = 0
        tn = 0
        for rx in c["vous"]:
            vn += len(rx.findall(clean))
        for rx in c["tu"]:
            tn += len(rx.findall(clean))
        if vn > 0 and tn > 0:
            snippet = " ".join(clean.split())
            findings.append(f"tu/vous dans le même fragment de dialogue: [{snippet[:200]}]")
    return findings


def check_anglicismes(text: str, cfg: dict) -> list:
    c = compile_regexes(cfg)
    findings = []
    for rx, msg in c["anglicismes"]:
        for m in rx.finditer(text):
            start = max(0, m.start() - 40)
            end = min(len(text), m.end() + 40)
            ctx = " ".join(text[start:end].split())
            findings.append(f"[{m.group(0)}] {msg}: ...{ctx}...")
    return findings


def check_elision(text: str, cfg: dict) -> list:
    terms = cfg.get("elision_h_terms", ["Hermione"])
    findings = []
    for term in terms:
        for m in re.finditer(r"\b(?:de|la|le|ce|cette)\s+" + re.escape(term) + r"\b", text):
            ctx = " ".join(text[max(0, m.start() - 10): m.end() + 10].split())
            findings.append(f"élision tronquée avant '{term}': ...{ctx}...")
    return findings


def check_register(text: str, cfg: dict) -> list:
    """
    Repère les interjections de registre à l'intérieur du dialogue et signale
    les fortes récurrences (candidats à une harmonisation comme Ok/Ouais/Oh).
    """
    findings = []
    reg = cfg.get("register_words", {})
    # on ne compte que dans les fragments de dialogue
    quotes = extract_quotes(text)
    quotes_text = "\n".join(quotes)
    for label, patterns in reg.items():
        if not patterns:
            continue
        count = 0
        examples = []
        for pat in patterns:
            for m in re.finditer(pat, quotes_text, flags=re.I):
                count += 1
                if len(examples) < 2:
                    ctx = " ".join(quotes_text[max(0, m.start() - 30): m.end() + 30].split())
                    examples.append(ctx)
        if count:
            ex = " | ".join(examples)
            findings.append(f"récurrence '{label}' dans le dialogue × {count}: {ex}")
    return findings


def check_recurrent_terms(text: str, cfg: dict) -> list:
    """
    Cercles de termes français qu'il faut vérifier en contexte pour cohérence
    (chaque terme devrait être retenu / écarté de façon cohérente).
    """
    circles = cfg.get("recurrent_circles", {})
    findings = []
    for label, patterns in circles.items():
        present = []
        for p in patterns:
            c = len(re.findall(p, text))
            if c:
                present.append(f"{p}={c}")
        if present:
            findings.append(f"champ récurrent '{label}': {', '.join(present)}")
    return findings


def scan_file(fname: str, cfg: dict) -> list:
    with open(fname, "r", encoding="utf-8") as fh:
        raw = fh.read()
    text = strip_comments(raw)
    checks = cfg["checks"]
    findings = []
    if checks.get("guillemets_balance", True):
        for f in check_guillemets(text, cfg):
            findings.append(f)
    if checks.get("vouvoiement", True):
        for f in check_vouvoiement(text, cfg):
            findings.append(f)
    if checks.get("anglicismes", True):
        for f in check_anglicismes(text, cfg):
            findings.append(f)
    if checks.get("elision_h", True):
        for f in check_elision(text, cfg):
            findings.append(f)
    if checks.get("register_words", True):
        for f in check_register(text, cfg):
            findings.append(f)
    if checks.get("recurrent_terms", True):
        for f in check_recurrent_terms(text, cfg):
            findings.append(f)
    return findings


class Args:
    all = False
    lo = None
    hi = None
    chapters = None
    fix = False
    write = False
    quiet = False


def parse_args(argv):
    args = Args()
    i = 0
    nums = []
    while i < len(argv):
        a = argv[i]
        if a == "--all":
            args.all = True
        elif a == "--fix":
            args.fix = True
        elif a == "--write":
            args.write = True
            args.fix = True
        elif a == "--quiet":
            args.quiet = True
        elif a == "--chapters":
            args.chapters = {int(x) for x in argv[i + 1].split(",")}
            i += 1
        else:
            try:
                nums.append(int(a))
            except ValueError:
                print(f"argument inconnu: {a}")
        i += 1
    if len(nums) == 2:
        args.lo, args.hi = nums[0], nums[1]
    elif len(nums) == 1:
        args.lo = args.hi = nums[0]
    return args


def main():
    args = parse_args(sys.argv[1:])
    cfg = load_config(CONFIG_FILE)
    files = get_chapter_files()
    targets = filter_files(files, cfg, args)
    if not targets:
        print("aucun chapitre sélectionné (vérifiez la plage dans scan-translation.json)")
        sys.exit(1)

    if args.fix:
        total_changed = 0
        for fname in targets:
            n = apply_fixes(fname, cfg, write=args.write,
                            show_diff=not args.quiet)
            if n and args.quiet:
                print(f"{fname}: {n} ligne(s) à corriger")
            total_changed += n
        mode = "appliqué" if args.write else "à corriger (dry-run)"
        print(f"\n=== {len(targets)} chapitre(s) analysé(s), "
              f"{total_changed} ligne(s) {mode} ===")
        if total_changed and not args.write:
            print("Relancer avec --write pour appliquer les corrections.")
        return

    total_findings = 0
    for fname in targets:
        findings = scan_file(fname, cfg)
        if not findings:
            continue
        print(f"\n### {fname}  ({len(findings)} point(s) à vérifier)")
        for f in findings:
            print(f"  - {f}")
        total_findings += len(findings)
    print(f"\n=== {len(targets)} chapitre(s) analysé(s), {total_findings} point(s) de relecture signalé(s) ===")


if __name__ == "__main__":
    main()
