"""Dokuz Mühür: AÇIK depodaki ücretsiz Mac koşucusunda imzasız arm64 iOS arşivi ve iPhone benzetiminde açılış denemesi (29 Ara 2026).

Depoda yalnız bu betik ve iş akışı durur; uygulama kaynağı yoktur. Girdi (dokuzmuhur-ios.zip.enc) ve çıktı (cikti.tar.enc) AES-256
ile şifrelidir, parola DOKUZMUHUR_PAROLA gizli değişkenindedir. Günlük herkese açık olduğundan derleme ayrıntısı yalnız şifreli çıktıdadır."""
import hashlib, json, os, plistlib, re, shutil, stat, subprocess, sys, tarfile, time, zipfile
from pathlib import Path

PAKET, SEMA = "com.zegroni.dokuzmuhur", "DokuzMuhur"
KOK = Path.cwd(); IS = KOK / "is"; CIKTI = KOK / "cikti"


def sart(ok, m):
    if not ok: sys.exit("HATA: " + m)


def sha(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def sifre(girdi, cikti, coz):
    o = next((y for y in ("/opt/homebrew/opt/openssl@3/bin/openssl", "/usr/local/opt/openssl@3/bin/openssl") if Path(y).exists()), "openssl")
    a = [o, "enc", *(["-d"] if coz else []), "-aes-256-cbc", "-pbkdf2", "-iter", "200000", "-salt", "-pass", "env:DOKUZMUHUR_PAROLA", "-in", str(girdi), "-out", str(cikti)]
    sart(subprocess.run(a, capture_output=True).returncode == 0, "şifre işlemi")


def kos(*a, gunluk=None, cwd=None, sure=1200, zorunlu=True):
    ort = {k: v for k, v in os.environ.items() if k != "DOKUZMUHUR_PAROLA"}
    if gunluk:
        with open(CIKTI / gunluk, "ab") as g: r = subprocess.run(a, stdout=g, stderr=subprocess.STDOUT, cwd=cwd, env=ort, timeout=sure)
        s = ""
    else:
        r = subprocess.run(a, capture_output=True, text=True, cwd=cwd, env=ort, timeout=sure); s = r.stdout
    if zorunlu: sart(r.returncode == 0, "komut: " + " ".join(map(str, a[:2])) + (" (günlük şifreli çıktıda)" if gunluk else ""))
    return s


def main():
    sart(os.environ.get("GITHUB_ACTIONS") == "true" and sys.platform == "darwin", "yalnız GitHub Mac koşucusunda")
    sart(len(os.environ.get("DOKUZMUHUR_PAROLA", "")) >= 32, "DOKUZMUHUR_PAROLA yok")
    surum, yapi, ozet, url = (os.environ.get(k, "").strip() for k in ("DM_SURUM", "DM_YAPI", "DM_SHA256", "DM_URL"))
    sart(re.fullmatch(r"\d+\.\d+\.\d+", surum) and re.fullmatch(r"\d{1,6}", yapi) and re.fullmatch(r"[0-9a-f]{64}", ozet), "girdi biçimi")
    sart(re.fullmatch(r"https://dokuzmuhur\.com/yapi-[0-9a-f]{24}/dokuzmuhur-ios\.zip\.enc", url), "adres biçimi")
    IS.mkdir(); CIKTI.mkdir()
    try: derle(surum, yapi, ozet, url)
    finally:
        with tarfile.open(IS / "cikti.tar", "w") as t: t.add(CIKTI, arcname="cikti")
        sifre(IS / "cikti.tar", KOK / "cikti.tar.enc", False)


def derle(surum, yapi, ozet, url):
    kos("curl", "-fsS", "--proto", "=https", "--retry", "5", "--retry-all-errors", "-o", str(IS / "k.enc"), url)
    sifre(IS / "k.enc", IS / "k.zip", True); sart(sha(IS / "k.zip") == ozet, "kaynak özeti farklı")
    with zipfile.ZipFile(IS / "k.zip") as z:
        for i in z.infolist():
            sart(not i.filename.startswith("/") and ".." not in Path(i.filename).parts, "yol")
            sart(Path(i.filename).suffix.lower() not in (".p12", ".p8", ".pem", ".key", ".mobileprovision"), "kaynakta imza malzemesi")
        z.extractall(IS / "kaynak")
    proje = next((IS / "kaynak").rglob("DokuzMuhur.xcodeproj")); print("kaynak doğrulandı |", kos("xcodebuild", "-version").splitlines()[0], "| SDK", kos("xcrun", "--sdk", "iphoneos", "--show-sdk-version").strip(), flush=True)
    ortak = ["-project", str(proje), "-scheme", SEMA, "-configuration", "Release", "-derivedDataPath", str(IS / "dd"), "CODE_SIGNING_ALLOWED=NO", "CODE_SIGNING_REQUIRED=NO", "CODE_SIGN_IDENTITY=", f"MARKETING_VERSION={surum}", f"CURRENT_PROJECT_VERSION={yapi}"]
    ars = IS / "DM.xcarchive"; kos("xcodebuild", *ortak, "-destination", "generic/platform=iOS", "-archivePath", str(ars), "archive", gunluk="arsiv.log")
    [app] = (ars / "Products/Applications").glob("*.app"); b = plistlib.loads((app / "Info.plist").read_bytes())
    sart((b["CFBundleIdentifier"], b["CFBundleShortVersionString"], str(b["CFBundleVersion"])) == (PAKET, surum, yapi), "kimlik/sürüm farklı")
    sart(kos("xcrun", "lipo", "-archs", str(app / b["CFBundleExecutable"])).split() == ["arm64"], "arm64 değil")
    sart((app / "Assets.car").is_file() and b.get("CFBundleIcons"), "simge yok"); (CIKTI / "simge.json").write_text(kos("xcrun", "assetutil", "--info", str(app / "Assets.car")))
    ipa = CIKTI / f"dokuzmuhur-{surum}-{yapi}-imzasiz.ipa"
    with zipfile.ZipFile(ipa, "x", zipfile.ZIP_DEFLATED) as z:
        for p in sorted(app.rglob("*")):
            if p.is_dir(): continue
            sart(not p.is_symlink(), "sembolik bağ"); i = zipfile.ZipInfo(f"Payload/{app.name}/{p.relative_to(app).as_posix()}"); i.create_system = 3; i.compress_type = zipfile.ZIP_DEFLATED
            i.external_attr = (stat.S_IFREG | (0o755 if p.stat().st_mode & 0o111 else 0o644)) << 16; z.writestr(i, p.read_bytes())
    (CIKTI / "kanit.json").write_text(json.dumps({"surum": surum, "yapi": yapi, "kaynakSha256": ozet, "ipaSha256": sha(ipa), "kosu": os.environ.get("GITHUB_RUN_ID")}, indent=1)); print("IPA hazır", ipa.stat().st_size, "bayt", flush=True)
    try: benzetim(ortak)
    except (Exception, SystemExit) as e: (CIKTI / "benzetim-hata.txt").write_text(repr(e)); print("benzetim denemesi tamamlanamadı (ayrıntı şifreli çıktıda)", flush=True)


def benzetim(ortak):
    """Uygulamayı iPhone benzetiminde açar; açılış, oyun ve ana ekran görüntüsü alır."""
    kos("xcodebuild", *ortak, "-sdk", "iphonesimulator", "-destination", "generic/platform=iOS Simulator", "build", gunluk="benzetim.log")
    app = next((IS / "dd/Build/Products/Release-iphonesimulator").glob("*.app"))
    d = json.loads(kos("xcrun", "simctl", "list", "devices", "available", "-j"))["devices"]
    u = [(k, c["udid"], c["name"]) for k, l in d.items() if "iOS" in k for c in l if c["name"].startswith("iPhone")]; sart(u, "iPhone benzetimi yok")
    _, kim, ad = sorted(u)[-1]; print("benzetim:", ad, flush=True)
    kos("xcrun", "simctl", "boot", kim); kos("xcrun", "simctl", "bootstatus", kim, "-b", sure=420); kos("xcrun", "simctl", "install", kim, str(app))
    resim = lambda n: kos("xcrun", "simctl", "io", kim, "screenshot", str(CIKTI / n), zorunlu=False)
    s = kos("xcrun", "simctl", "launch", kim, PAKET, "-AppleLanguages", "(tr)", "-AppleLocale", "tr_TR"); pid = s.strip().split()[-1]; time.sleep(1); resim("1-acilis.png")
    for n in range(2, 6): time.sleep(20); resim(f"{n}-oyun.png")
    print("süreç ayakta" if subprocess.run(["ps", "-p", pid], capture_output=True).returncode == 0 else "SÜREÇ KAPANMIŞ", flush=True)
    kos("xcrun", "simctl", "launch", kim, "com.apple.Preferences", zorunlu=False); time.sleep(4); kos("xcrun", "simctl", "terminate", kim, "com.apple.Preferences", zorunlu=False); time.sleep(4); resim("6-ana-ekran.png")
    print("benzetim denemesi bitti", flush=True)


if __name__ == "__main__": main()
