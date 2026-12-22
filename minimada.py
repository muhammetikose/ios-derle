"""Minimada: GitHub'ın AÇIK depodaki ücretsiz standart Mac koşucusunda imzasız arm64 iOS arşivi (21 Ara 2026).

Neden açık depo: özel depoların Mac kotası ($12/ay) ve Codemagic'in 250 dk'sı doldu; açık depoda standart koşucu ücretsiz.
Depoda yalnız bu betik ve iş akışı var; oyun kodu yok. Girdi: minimada-ios-xcode.zip.enc (AES-256, parola gizli değişken
MINIMADA_PAROLA); ya girdi_url'den ya da Release varlığından gelir. Çıktı: unsigned-output.tar.enc (aynı parolayla). Günlükler herkese açık olduğundan
derleme günlüğü yalnız şifreli çıkar; ekrana yalnız sayılar ve hata sayısı basılır."""
import hashlib, json, os, plistlib, re, shutil, stat, subprocess, sys, tarfile, time, zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

BUNDLE = "com.zegroni.ada"
ZIP_NAME = "minimada-ios-xcode.zip"
MAX_IPA = 1800 * 1024 * 1024


def require(ok, msg):
    if not ok:
        print("HATA: " + msg, file=sys.stderr)
        sys.exit(1)


def sha_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def openssl():
    for y in ("/opt/homebrew/opt/openssl@3/bin/openssl", "/usr/local/opt/openssl@3/bin/openssl"):
        if Path(y).exists(): return y
    return "openssl"


def sifre(girdi, cikti, coz):
    # Parola ortamdan okunur (komut satırına ve günlüğe girmez)
    a = [openssl(), "enc", "-aes-256-cbc", "-pbkdf2", "-iter", "200000", "-salt", "-pass", "env:MINIMADA_PAROLA", "-in", str(girdi), "-out", str(cikti)]
    if coz: a.insert(3, "-d")
    r = subprocess.run(a, capture_output=True)
    require(r.returncode == 0, "şifre işlemi başarısız")


def run(args, cwd=None, env=None, log=None):
    if log:
        with open(log, "ab") as out:
            r = subprocess.run(args, cwd=cwd, env=env, stdout=out, stderr=subprocess.STDOUT)
        if r.returncode != 0:
            L = Path(log).read_text(errors="replace").splitlines()
            print("hata satırı sayısı:", sum(1 for x in L if "error:" in x))
    else:
        r = subprocess.run(args, cwd=cwd, env=env, capture_output=True, text=True)
    require(r.returncode == 0, "komut başarısız: " + " ".join(map(str, args[:2])) + (" (günlük şifreli çıktıda)" if log else ""))
    return None if log else r.stdout


def cikti_sifrele(root):
    out = root / "unsigned-output"
    out.mkdir(exist_ok=True)
    for g in (root / "work").glob("*.log"): shutil.copy(g, out / g.name)
    tar = root / "cikti.tar"
    with tarfile.open(tar, "w") as t: t.add(out, arcname="unsigned-output")
    sifre(tar, root / "unsigned-output.tar.enc", False)
    tar.unlink()


def parcalari_birlestir(work):
    """Tek büyük dosya tarayıcıdan yüklenirken yarıda kesiliyor; girdi .enc.p00, .enc.p01… parçalarıyla da gelebilir."""
    tam = work / (ZIP_NAME + ".enc")
    parca = sorted(work.glob(ZIP_NAME + ".enc.p*"))
    if not parca:
        require(tam.exists(), "Release'te girdi yok")
        return
    require(not tam.exists(), "hem tam dosya hem parça var")
    require([p.name[-3:] for p in parca] == ["p%02d" % i for i in range(len(parca))], "parça eksik ya da sırasız")
    with tam.open("wb") as t:
        for p in parca:
            with p.open("rb") as s: shutil.copyfileobj(s, t, 1 << 20)
            p.unlink()


def paralel_indir(url, hedef, parca=48, es=16):
    """Okyanus ötesi tek bağlantı 400 KB/sn kalıyordu (1,2 GB 50 dakika, 22 Ara 2026): dosya aralıklara bölünür, 16'sı birden iner."""
    t0 = time.monotonic()
    bas = run(["curl", "-fsSI", "--proto", "=https", "--retry", "5", "--retry-all-errors", url])
    boy = int(re.search(r"(?im)^content-length:\s*(\d+)", bas)[1])
    require(boy > 0 and "accept-ranges: bytes" in bas.lower(), "sunucu aralıklı indirmeyi desteklemiyor")
    adim = (boy + parca - 1) // parca

    def al(i):
        a, b = i * adim, min(boy, (i + 1) * adim) - 1
        p = hedef.with_name(f"{hedef.name}.i{i:02d}")
        for _ in range(6):
            subprocess.run(["curl", "-fsS", "--proto", "=https", "--retry", "5", "--retry-all-errors", "--retry-delay", "3", "--speed-limit", "20000",
                            "--speed-time", "40", "-r", f"{a}-{b}", "-o", str(p), url], capture_output=True)
            if p.exists() and p.stat().st_size == b - a + 1: return p
        return None

    with ThreadPoolExecutor(es) as h: L = list(h.map(al, range(parca)))
    require(all(L), "indirme eksik kaldı")
    with hedef.open("wb") as t:
        for p in L:
            with p.open("rb") as s: shutil.copyfileobj(s, t, 1 << 20)
            p.unlink()
    require(hedef.stat().st_size == boy, "indirilen boy farklı")
    print(f"girdi indi: {boy >> 20} MB, {time.monotonic() - t0:.0f} sn", flush=True)


def check_export(project, version, build):
    info = project / "Info.plist"
    data = plistlib.loads(info.read_bytes())
    require(data.get("CFBundleIdentifier") in (BUNDLE, "$(PRODUCT_BUNDLE_IDENTIFIER)", "${PRODUCT_BUNDLE_IDENTIFIER}"), "Xcode uygulama kimliği farklı")
    require(data.get("CFBundleShortVersionString") in ("1.0", version, "$(MARKETING_VERSION)"), "beklenmeyen Xcode sürümü")
    require(str(data.get("CFBundleVersion")) in (build, "$(CURRENT_PROJECT_VERSION)"), "beklenmeyen Xcode yapı numarası")
    data["CFBundleShortVersionString"] = version
    data["CFBundleVersion"] = build
    info.write_bytes(plistlib.dumps(data, sort_keys=False))


def main():
    require(sys.platform == "darwin" and os.environ.get("GITHUB_ACTIONS") == "true", "yalnız GitHub Mac koşucusunda")
    require(len(os.environ.get("MINIMADA_PAROLA", "")) >= 32, "MINIMADA_PAROLA gizli değişkeni yok")
    tag = os.environ.get("MINIMADA_RELEASE_TAG", "")
    version = os.environ.get("MINIMADA_VERSION", "")
    build = os.environ.get("MINIMADA_BUILD", "")
    want = os.environ.get("MINIMADA_EXPORT_SHA256", "").lower()
    require(re.fullmatch(r"minimada-ios-[0-9.]+-[0-9]+", tag) is not None, "release_tag biçimi")
    require(re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version) is not None, "version biçimi")
    require(re.fullmatch(r"[0-9]{1,6}", build) is not None, "build biçimi")
    require(re.fullmatch(r"[0-9a-f]{64}", want) is not None, "export_sha256 biçimi")
    require(re.fullmatch(r"(https://minimada\.com/yapi-[0-9a-f]{24}/minimada-ios-xcode\.zip\.enc)?", os.environ.get("MINIMADA_GIRDI_URL", "").strip()) is not None, "girdi_url biçimi")
    repo = os.environ["GITHUB_REPOSITORY"]

    root = Path.cwd()
    work = root / "work"
    work.mkdir()
    try:
        derle(root, work, repo, tag, version, build, want)
    finally:
        cikti_sifrele(root)


def derle(root, work, repo, tag, version, build, want):
    url = os.environ.get("MINIMADA_GIRDI_URL", "").strip()
    if url:
        # Şifreli girdi kısa süreliğine kendi sunucumuzda durur (tarayıcıdan büyük yükleme yarıda kesiliyordu); iş bitince silinir.
        paralel_indir(url, work / (ZIP_NAME + ".enc"))
    else:
        run(["gh", "release", "download", tag, "--repo", repo, "--pattern", ZIP_NAME + ".enc*", "--dir", str(work)])
        parcalari_birlestir(work)
    z = work / ZIP_NAME
    sifre(work / (ZIP_NAME + ".enc"), z, True)
    (work / (ZIP_NAME + ".enc")).unlink()
    require(sha_file(z) == want, "ZIP SHA256 dispatch girdisiyle uyuşmuyor")
    print("girdi çözüldü ve doğrulandı", flush=True)

    env = os.environ.copy()
    for k in ("GH_TOKEN", "GITHUB_TOKEN", "MINIMADA_PAROLA"):
        env.pop(k, None)
    src = work / "xcode"
    with zipfile.ZipFile(z) as arc:
        for info in arc.infolist():
            name = info.filename
            require(not name.startswith("/") and ".." not in Path(name).parts, "ZIP yol kaçışı: " + name)
            require(Path(name).suffix.lower() not in (".p12", ".p8", ".pem", ".key", ".jks", ".mobileprovision"), "arşivde imza malzemesi olmamalı")
        arc.extractall(src)
    # zipfile izinleri korumaz: çalıştırılabilir bitleri dış özniteliklerden geri yükle.
    with zipfile.ZipFile(z) as arc:
        for info in arc.infolist():
            mode = (info.external_attr >> 16) & 0o777
            if mode and not info.is_dir():
                os.chmod(src / info.filename, mode)
    projs = [p for p in src.rglob("Unity-iPhone.xcodeproj") if "Pods" not in p.parts]
    require(len(projs) == 1, "Unity-iPhone.xcodeproj tek olmalı")
    project = projs[0].parent
    check_export(project, version, build)

    print(run(["xcodebuild", "-version"], env=env).strip().splitlines()[0])
    print("iphoneos SDK", run(["xcrun", "--sdk", "iphoneos", "--show-sdk-version"], env=env).strip())
    if (project / "Podfile").exists():
        run(["pod", "install", "--repo-update"], cwd=project, env=env, log=work / "pods.log")
        ws = project / "Unity-iPhone.xcworkspace"
        target = ["-workspace", str(ws)]
    else:
        target = ["-project", str(projs[0])]
    archive = work / "Minimada.xcarchive"
    run(["xcodebuild", *target, "-scheme", "Unity-iPhone", "-configuration", "Release",
         "-destination", "generic/platform=iOS", "-archivePath", str(archive),
         "-derivedDataPath", str(work / "DerivedData"),
         "CODE_SIGNING_ALLOWED=NO", "CODE_SIGNING_REQUIRED=NO", "CODE_SIGN_IDENTITY=",
         f"MARKETING_VERSION={version}", f"CURRENT_PROJECT_VERSION={build}", "archive"],
        cwd=project, env=env, log=work / "xcodebuild.log")

    apps = list((archive / "Products/Applications").glob("*.app"))
    require(len(apps) == 1, "arşivde tek .app olmalı")
    app = apps[0]
    info = plistlib.loads((app / "Info.plist").read_bytes())
    require(info.get("CFBundleIdentifier") == BUNDLE, "bundle kimliği farklı: " + str(info.get("CFBundleIdentifier")))
    require(info.get("CFBundleShortVersionString") == version and str(info.get("CFBundleVersion")) == build,
            "sürüm/yapı farklı: " + str(info.get("CFBundleShortVersionString")) + "/" + str(info.get("CFBundleVersion")))
    require(not (app / "embedded.mobileprovision").exists(), "profil gömülü olmamalı")
    exe = info["CFBundleExecutable"]
    archs = run(["xcrun", "lipo", "-archs", str(app / exe)], env=env).split()
    require(archs == ["arm64"], "arm64 değil: " + " ".join(archs))

    out = root / "unsigned-output"
    out.mkdir(exist_ok=True)
    ipa = out / f"minimada-{version}-{build}-imzasiz.ipa"
    count = 0
    with zipfile.ZipFile(ipa, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=6, allowZip64=True) as pkg:
        for path in sorted(app.rglob("*")):
            rel = path.relative_to(app).as_posix()
            name = "Payload/" + app.name + "/" + rel
            if path.is_symlink():
                target_link = os.readlink(path)
                require(not os.path.isabs(target_link) and path.resolve().is_relative_to(app.resolve()), "sembolik bağ kaçışı")
                item = zipfile.ZipInfo(name); item.create_system = 3
                item.external_attr = (stat.S_IFLNK | 0o777) << 16
                pkg.writestr(item, target_link.encode())
            elif path.is_dir():
                continue
            else:
                item = zipfile.ZipInfo(name); item.create_system = 3
                item.external_attr = (stat.S_IFREG | (0o755 if path.stat().st_mode & 0o111 else 0o644)) << 16
                item.compress_type = zipfile.ZIP_DEFLATED
                with path.open("rb") as s, pkg.open(item, "w", force_zip64=True) as t:
                    shutil.copyfileobj(s, t, 1 << 20)
            count += 1
    require(ipa.stat().st_size <= MAX_IPA, "IPA sınırı aşıldı")
    kanit = {"releaseTag": tag, "exportZipSha256": want, "ciCommit": os.environ.get("GITHUB_SHA"),
             "runId": os.environ.get("GITHUB_RUN_ID"), "bundleId": BUNDLE, "version": version, "build": build,
             "ipa": ipa.name, "ipaSha256": sha_file(ipa), "ipaBytes": ipa.stat().st_size, "appFileCount": count,
             "architectures": archs, "distributionSigned": False}
    (out / "kanit.json").write_text(json.dumps(kanit, indent=2, ensure_ascii=False) + "\n")
    print("IPA hazır:", kanit["ipaBytes"], "bayt,", count, "dosya")


if __name__ == "__main__":
    main()
