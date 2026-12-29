"""Yedi Sancak: AÇIK depodaki standart Mac koşucusunda imzasız arm64 iOS arşivi (22 Ara 2026).

Bu dosya ile iş akışı herkese açıktır; oyun kodu ve sır içermez. Girdi: yedisancak-ios-xcode.zip.enc (AES-256, parola depo
gizli değişkeni YEDISANCAK_PAROLA); girdi_url verilirse oradan, verilmezse Release varlığından iner. Çıktı: aynı parolayla şifreli unsigned-output.tar.enc.
Koşu günlüğü de herkese açıktır: ekrana yalnız sabit iletiler ve sayılar basılır. Dosya adı, beklenen/bulunan değer,
hata izi ve derleme günlüğü yalnız şifreli çıktıdaki *.log dosyalarına yazılır.

sifre, proje_denetle ve ipa_denetle işlevlerini Linux'taki yerel hazırlık ve çözme betikleri de kullanır."""
import hashlib, json, os, plistlib, re, shutil, stat, subprocess, sys, tarfile, traceback, zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

BUNDLE = "com.zegroni.yedisancak"
FIREBASE, GOOGLE_SKAN = "GoogleService-Info.plist", "cstr6suwn9.skadnetwork"
UYGULAMA = "YediSancak"
ENC_NAME = "yedisancak-ios-xcode.zip.enc"
CIKTI_NAME = "unsigned-output.tar.enc"
# Şifreli girdinin geçici adresi (1 GB tarayıcıdan Release'e yüklenirken yarıda kesiliyor); klasör koşudan sonra silinir.
GIRDI_ADRESI = re.compile(r"https://yedisancak\.com/yapi-[0-9a-f]{24}/" + re.escape(ENC_NAME))
MAX_IPA = 1800 * 1024 * 1024
MIN_IOS = "15.0"
# Varsayılan 27. macos-26 görüntüsünde Xcode 27 yoktur; iş akışı o koşucuda 26 verir (App Store 27'yi Nisan 2027'den sonra ister).
MIN_XCODE = 26 if os.environ.get("YS_MIN_XCODE") == "26" else 27
# Oyunun istediği iOS izinleri (NS…UsageDescription). Yeni izin eklenirse burası bilinçli olarak güncellenir.
IZINLER = frozenset()
YONLER = {"UIInterfaceOrientationLandscapeLeft", "UIInterfaceOrientationLandscapeRight"}


class Hata(Exception):
    """mesaj herkese açık günlüğe basılır; ayrinti yalnız şifreli günlüğe ve yerel ekrana gider."""
    def __init__(self, mesaj, ayrinti=""):
        super().__init__(mesaj)
        self.mesaj, self.ayrinti = mesaj, str(ayrinti)


def require(ok, mesaj, ayrinti=""):
    if not ok:
        raise Hata(mesaj, ayrinti)


def sha_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def surum_denetle(etiket, surum, yapi, sha):
    require(re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", surum) is not None, "sürüm biçimi", surum)
    require(re.fullmatch(r"[1-9][0-9]{0,5}", yapi) is not None, "yapı biçimi", yapi)
    require(etiket == f"yedisancak-ios-{surum}-{yapi}", "etiket, sürüm ve yapıyla uyuşmuyor", etiket)
    require(re.fullmatch(r"[0-9a-f]{64}", sha) is not None, "SHA-256 biçimi", sha)


# --- Şifre ----------------------------------------------------------------------------------------------------------

def openssl():
    for y in ("/opt/homebrew/opt/openssl@3/bin/openssl", "/usr/local/opt/openssl@3/bin/openssl"):
        if Path(y).exists():
            return y
    return "openssl"


def sifre(girdi, cikti, parola, coz=False):
    """Parola yalnız openssl sürecinin ortamına verilir; komut satırına ve günlüğe girmez. Yarım dosya bırakmaz."""
    gecici = Path(str(cikti) + ".yarim")
    a = [openssl(), "enc", *(["-d"] if coz else []), "-aes-256-cbc", "-pbkdf2", "-iter", "200000", "-salt",
         "-pass", "env:CIKTI_PAROLA", "-in", str(girdi), "-out", str(gecici)]
    r = subprocess.run(a, capture_output=True, text=True, env={"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "CIKTI_PAROLA": parola})
    if r.returncode != 0:
        gecici.unlink(missing_ok=True)
        raise Hata("şifre çözülemedi (parola yanlış ya da dosya bozuk)" if coz else "şifreleme başarısız", r.stderr)
    os.replace(gecici, cikti)


def parola_oku(dosya):
    """Yalnız yerel betikler kullanır; Mac'te parola gizli değişkenden gelir."""
    require(not Path(dosya).stat().st_mode & 0o077, "parola dosyasını başkaları okuyabiliyor (chmod 600)", dosya)
    satir = Path(dosya).read_text(encoding="utf-8").splitlines()
    require(len(satir) == 1 and re.fullmatch(r"[!-~]{32,}", satir[0]) is not None, "parola dosyası tek satır ve en az 32 karakter olmalı (boşluksuz)")
    return satir[0]


# --- Denetimler (Mac'te ve Linux'ta aynı) ---------------------------------------------------------------------------

def yollari_denetle(arc):
    adlar = set()
    for i in arc.infolist():
        require(not i.filename.startswith("/") and "\\" not in i.filename and ".." not in Path(i.filename).parts, "arşivde güvensiz yol", i.filename)
        require(i.filename not in adlar, "arşivde yinelenen dosya", i.filename)
        adlar.add(i.filename)
    return adlar


def plist_denetle(info, surum, yapi):
    """Kaynak Info.plist ile derlenmiş uygulamanınkinde ortak olan alanlar."""
    bulunan = (info.get("CFBundleShortVersionString"), str(info.get("CFBundleVersion")))
    require(bulunan == (surum, yapi), "Info.plist sürümü ya da yapısı farklı", bulunan)
    beklenen = {"CFBundlePackageType": "APPL", "CFBundleDisplayName": "Yedi Sancak", "LSRequiresIPhoneOS": True,
                "ITSAppUsesNonExemptEncryption": False, "UIRequiresFullScreen": True}
    farkli = {k: info.get(k) for k, v in beklenen.items() if info.get(k) != v}
    require(not farkli, "Info.plist zorunlu alanları farklı", farkli)
    require({"arm64", "metal"} <= set(info.get("UIRequiredDeviceCapabilities", [])), "Info.plist cihaz yetenekleri farklı")
    require(set(info.get("UISupportedInterfaceOrientations", [])) == YONLER, "Info.plist ekran yönleri farklı")
    izin = {k for k in info if k.startswith("NS") and k.endswith("UsageDescription")}
    require(izin == IZINLER, "iOS izinleri beklenenden farklı", sorted(izin ^ IZINLER))
    require(not (info.get("NSAppTransportSecurity") or {}).get("NSAllowsArbitraryLoads"), "şifresiz bağlantıya izin verilmiş")


def olcum_denetle(arc, on_ek, adlar, info):
    """Yükleme ölçümü (IosOlcum.cs, 1.0.14'ten beri): Firebase yapılandırması bu uygulamanın, SKAdNetwork kimliği yazılı, izleme izni yok."""
    require(on_ek + FIREBASE in adlar, "Firebase yapılandırması eksik")
    require(plistlib.loads(arc.read(on_ek + FIREBASE)).get("BUNDLE_ID") == BUNDLE, "Firebase yapılandırması başka uygulamanın")
    require(GOOGLE_SKAN in {a.get("SKAdNetworkIdentifier") for a in info.get("SKAdNetworkItems", [])}, "SKAdNetwork kimliği eksik")
    require(info.get("GOOGLE_ANALYTICS_DEFAULT_ALLOW_AD_PERSONALIZATION_SIGNALS") is False, "reklam kişiselleştirme kapalı değil")


def oyun_verisi_denetle(arc, on_ek, adlar):
    meta, veri = on_ek + "Data/Managed/Metadata/global-metadata.dat", on_ek + "Data/data.unity3d"
    require(meta in adlar and veri in adlar, "oyun verisi ya da IL2CPP üst verisi eksik")
    with arc.open(meta) as f:
        require(f.read(4) == b"\xaf\x1b\xb1\xfa", "IL2CPP üst verisi bozuk")
    # UnityFS başlığı: imza, biçim, iki sıfır sonlu sürüm, ardından toplam uzunluk.
    with arc.open(veri) as f:
        bas = f.read(256)
    alan = bas[12:].split(b"\0", 2) if bas.startswith(b"UnityFS\0") else []
    require(len(alan) == 3 and len(alan[2]) >= 8 and int.from_bytes(alan[2][:8], "big") == arc.getinfo(veri).file_size,
            "oyun verisi bozuk ya da eksik")


def proje_denetle(zip_yolu, surum, yapi):
    """Unity'nin Xcode dışa aktarımı (ZIP kökünde). Derleme dakikası harcanmadan önce koşar."""
    with zipfile.ZipFile(zip_yolu) as arc:
        adlar = yollari_denetle(arc)
        bag = [i.filename for i in arc.infolist() if stat.S_ISLNK(i.external_attr >> 16)]
        require(not bag, "Xcode ZIP'inde sembolik bağ var (desteklenmiyor)", bag[:5])
        for ad in ("Info.plist", "build-info.json", "Unity-iPhone.xcodeproj/project.pbxproj"):
            require(ad in adlar, "Xcode ZIP'inin kökünde beklenen dosya yok", ad)
        require(len([a for a in adlar if a.endswith("Unity-iPhone.xcodeproj/project.pbxproj")]) == 1, "Unity-iPhone.xcodeproj tek olmalı")
        bilgi = json.loads(arc.read("build-info.json"))
        require((bilgi.get("target"), bilgi.get("result"), bilgi.get("errors")) == ("iOS", "Succeeded", 0), "Unity dışa aktarımı başarılı değil", bilgi)
        proje = arc.read("Unity-iPhone.xcodeproj/project.pbxproj").decode()
        require(re.search(r'PRODUCT_BUNDLE_IDENTIFIER\s*=\s*"?' + re.escape(BUNDLE) + r'"?\s*;', proje) is not None, "Xcode hedefinde paket kimliği yok")
        require("libGameAssembly.a in Frameworks" in proje and re.search(r"name\s*=\s*GameAssembly;", proje) is not None, "Xcode projesinde GameAssembly hedefi yok")
        for anahtar, deger in (("ARCHS", "arm64"), ("IPHONEOS_DEPLOYMENT_TARGET", MIN_IOS), ("TARGETED_DEVICE_FAMILY", "1,2")):
            bulunan = {d.strip().strip('"') for d in re.findall(r"\b" + anahtar + r"\s*=\s*([^;]+);", proje)}
            require(bulunan == {deger}, "Xcode derleme ayarı farklı: " + anahtar, bulunan)
        info = plistlib.loads(arc.read("Info.plist"))
        require(info.get("CFBundleIdentifier") in (BUNDLE, "$(PRODUCT_BUNDLE_IDENTIFIER)", "${PRODUCT_BUNDLE_IDENTIFIER}"), "Info.plist paket kimliği farklı", info.get("CFBundleIdentifier"))
        plist_denetle(info, surum, yapi)
        olcum_denetle(arc, "", adlar, info)
        require("Podfile" in adlar and FIREBASE + " in Resources" in proje, "Xcode projesinde Firebase adımı eksik")
        kod = [a for a in adlar if a.startswith("Il2CppOutputProject/Source/il2cppOutput/") and a.endswith(".cpp")]
        require(kod, "IL2CPP çıktısı eksik")
        # GameAssembly bu araçla Mac üzerinde derlenir; koşucu yalnız arm64.
        require("Il2CppOutputProject/IL2CPP/build/deploy_arm64/il2cpp" in adlar, "arm64 IL2CPP derleyicisi eksik")
        oyun_verisi_denetle(arc, "", adlar)
    return {"build_id": bilgi.get("build_id"), "unity": bilgi.get("unity"), "dosya": len(adlar), "il2cpp_cpp": len(kod)}


def arm64_mi(veri):
    # İnce (tek mimarili) 64 bit Mach-O ve CPU_TYPE_ARM64
    return veri[:4] == b"\xcf\xfa\xed\xfe" and veri[4:8] == b"\x0c\x00\x00\x01"


def ipa_denetle(ipa, surum, yapi):
    """İmzasız Payload IPA'nın kendisi: imza betiğine giden dosya budur."""
    with zipfile.ZipFile(ipa) as arc:
        adlar = yollari_denetle(arc)
        koken = {"/".join(a.split("/")[:2]) for a in adlar}
        require(koken == {f"Payload/{UYGULAMA}.app"}, "Payload içinde tek uygulama olmalı", sorted(koken)[:5])
        k = f"Payload/{UYGULAMA}.app/"
        require(k + "Info.plist" in adlar, "uygulamada Info.plist yok")
        info = plistlib.loads(arc.read(k + "Info.plist"))
        require(info.get("CFBundleIdentifier") == BUNDLE, "paket kimliği farklı", info.get("CFBundleIdentifier"))
        plist_denetle(info, surum, yapi)
        olcum_denetle(arc, k, adlar, info)
        require(info.get("CFBundleExecutable") == UYGULAMA, "çalıştırılabilir dosya adı farklı", info.get("CFBundleExecutable"))
        require(info.get("CFBundleSupportedPlatforms") == ["iPhoneOS"] and info.get("DTPlatformName") == "iphoneos", "iPhone cihaz derlemesi değil")
        require(info.get("MinimumOSVersion") == MIN_IOS and info.get("UIDeviceFamily") == [1, 2], "en düşük iOS ya da cihaz ailesi farklı",
                (info.get("MinimumOSVersion"), info.get("UIDeviceFamily")))
        require(str(info.get("DTXcode", "")).isdigit() and int(info["DTXcode"]) >= MIN_XCODE * 100, "Xcode sürümü eski", info.get("DTXcode"))
        simge = ((info.get("CFBundleIcons") or {}).get("CFBundlePrimaryIcon") or {}).get("CFBundleIconName")
        require(simge == "AppIcon" and k + "Assets.car" in adlar, "uygulama simgesi eksik", simge)
        require(not any(a.endswith("embedded.mobileprovision") for a in adlar), "imzasız pakette profil var")
        catki = k + "Frameworks/UnityFramework.framework/"
        require(catki + "PrivacyInfo.xcprivacy" in adlar, "gizlilik bildirimi eksik")
        for ad in (k + UYGULAMA, catki + "UnityFramework"):
            require(ad in adlar, "çalıştırılabilir dosya eksik", ad)
            require((arc.getinfo(ad).external_attr >> 16) & 0o111, "çalıştırma izni kaybolmuş", ad)
            veri = arc.read(ad)
            require(arm64_mi(veri), "çalıştırılabilir dosya arm64 değil", ad)
            # GameAssembly statik kitaplığı UnityFramework'e bağlanır.
            require(not ad.endswith("UnityFramework") or b"il2cpp_init" in veri, "UnityFramework içinde IL2CPP yok")
            require(not ad.endswith("UnityFramework") or b"FIRApp" in veri, "UnityFramework içinde Firebase yok")
        oyun_verisi_denetle(arc, k, adlar)
        dosya = sum(not i.is_dir() for i in arc.infolist())
    require(Path(ipa).stat().st_size <= MAX_IPA, "IPA sınırı aşıldı")
    return {"dosya": dosya, "xcode": info["DTXcode"], "xcodeYapi": info.get("DTXcodeBuild"), "sdk": info.get("DTSDKName")}


# --- Mac koşusu -----------------------------------------------------------------------------------------------------

def ayrinti_yaz(work, metin):
    with open(work / "ayrinti.log", "a", encoding="utf-8") as f:
        f.write(metin.rstrip() + "\n")


def pod_hedefi(podfile):
    """Firebase'in yardımcı pod'ları iOS 9-12 hedefler, Xcode 27 iOS 15'ten küçüğünü derlemez: hepsi oyunun en düşük sürümüne çekilir."""
    s = podfile.read_text(encoding="utf-8")
    if "post_install" in s:  # Unity tarafı eklemiş; CocoaPods ikincisini kabul etmez
        return
    m = re.search(r"^platform :ios, '(\d+(?:\.\d+)*)'", s, re.M)
    require(m, "Podfile'da en düşük iOS sürümü yok")
    podfile.write_text(s.rstrip("\n") + f"""

post_install do |installer|
  installer.pods_project.targets.each do |t|
    t.build_configurations.each {{ |c| c.build_settings['IPHONEOS_DEPLOYMENT_TARGET'] = '{m[1]}' }}
  end
end
""", encoding="utf-8")


def run(args, work, cwd=None, env=None, log=None, sure=600):
    """Araç çıktısı ekrana gitmez: uzun işler log dosyasına, kısa işlerin hata çıktısı ayrinti.log'a."""
    ad = Path(str(args[0])).name
    try:
        if log:
            with open(work / log, "ab") as out:
                r = subprocess.run(args, cwd=cwd, env=env, stdout=out, stderr=subprocess.STDOUT, timeout=sure)
            if r.returncode != 0:
                satir = (work / log).read_text(errors="replace").splitlines()
                print("hata satırı sayısı:", sum("error:" in x for x in satir), flush=True)
            cikti = ""
        else:
            r = subprocess.run(args, cwd=cwd, env=env, capture_output=True, text=True, timeout=sure)
            cikti = r.stdout + r.stderr
    except subprocess.TimeoutExpired:
        raise Hata("süre doldu: " + ad, args) from None
    require(r.returncode == 0, "komut başarısız: " + ad, f"{args}\n{cikti}")
    return None if log else r.stdout


def ipa_paketle(app, ipa):
    with zipfile.ZipFile(ipa, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=6, allowZip64=True) as pkg:
        for path in sorted(app.rglob("*")):
            item = zipfile.ZipInfo("Payload/" + app.name + "/" + path.relative_to(app).as_posix())
            item.create_system = 3
            if path.is_symlink():
                hedef = os.readlink(path)
                require(not os.path.isabs(hedef) and path.resolve().is_relative_to(app.resolve()), "sembolik bağ kaçışı", path)
                item.external_attr = (stat.S_IFLNK | 0o777) << 16
                pkg.writestr(item, hedef.encode())
            elif path.is_file():
                item.external_attr = (stat.S_IFREG | (0o755 if path.stat().st_mode & 0o111 else 0o644)) << 16
                item.compress_type = zipfile.ZIP_DEFLATED
                with path.open("rb") as s, pkg.open(item, "w", force_zip64=True) as t:
                    shutil.copyfileobj(s, t, 1 << 20)


def paralel_indir(url, hedef, parca=48, es=16):
    """Okyanus ötesi tek bağlantı yavaş kalıyor: dosya aralıklara bölünür, 16'sı birden iner (Minimada, 22 Ara 2026)."""
    def curl(*a):
        return subprocess.run(["curl", "-fsS", "--proto", "=https", "--retry", "5", "--retry-all-errors", "--retry-delay", "3", *a, url], capture_output=True, text=True)
    bas = curl("-I")
    boy = re.search(r"(?im)^content-length:\s*(\d+)", bas.stdout)
    require(bas.returncode == 0 and boy and int(boy[1]) > 0, "girdi adresi yanıt vermiyor", bas.stderr)
    require("accept-ranges: bytes" in bas.stdout.lower(), "sunucu aralıklı indirmeyi desteklemiyor")
    boy = int(boy[1])
    adim = (boy + parca - 1) // parca

    def al(i):
        a, b = i * adim, min(boy, (i + 1) * adim) - 1
        p = hedef.with_name(f"{hedef.name}.i{i:02d}")
        for _ in range(6 if b >= a else 0):
            curl("--speed-limit", "20000", "--speed-time", "40", "-r", f"{a}-{b}", "-o", str(p))
            if p.exists() and p.stat().st_size == b - a + 1:
                return p
        return None if b >= a else ""

    with ThreadPoolExecutor(es) as h:
        parcalar = list(h.map(al, range(parca)))
    require(None not in parcalar, "indirme eksik kaldı")
    with open(hedef, "wb") as t:
        for p in filter(None, parcalar):
            with open(p, "rb") as s:
                shutil.copyfileobj(s, t, 1 << 20)
            p.unlink()
    require(hedef.stat().st_size == boy, "indirilen boy farklı")


def derle(work, out, etiket, surum, yapi, sha, parola, gh_token, url=""):
    env = os.environ.copy()  # CIKTI_PAROLA ve GH_TOKEN main'de ortamdan silindi: Xcode ve betikleri görmez
    if url:
        paralel_indir(url, work / ENC_NAME)
    else:
        run(["gh", "release", "download", etiket, "--repo", os.environ["GITHUB_REPOSITORY"], "--pattern", ENC_NAME, "--dir", str(work)],
            work, env={**env, "GH_TOKEN": gh_token}, sure=1200)
    z = work / "xcode.zip"
    sifre(work / ENC_NAME, z, parola, coz=True)
    (work / ENC_NAME).unlink()
    require(sha_file(z) == sha, "ZIP SHA-256 iş akışı girdisiyle uyuşmuyor")
    ozet = proje_denetle(z, surum, yapi)

    project = work / "xcode"
    with zipfile.ZipFile(z) as arc:
        arc.extractall(project)
        for i in arc.infolist():  # zipfile izinleri korumaz: dış özniteliklerden geri yükle
            mod = (i.external_attr >> 16) & 0o777
            if mod and not i.is_dir():
                os.chmod(project / i.filename, mod | 0o600)
    z.unlink()

    xcode = run(["xcodebuild", "-version"], work, env=env).split()
    print("Xcode", xcode[1], "| iphoneos SDK", run(["xcrun", "--sdk", "iphoneos", "--show-sdk-version"], work, env=env).strip(), flush=True)
    require(int(xcode[1].split(".")[0]) >= MIN_XCODE, "koşucuda beklenen Xcode yok", xcode)
    if (project / "Podfile").exists():
        pod_hedefi(project / "Podfile")
        run(["pod", "install", "--repo-update"], work, cwd=project, env=env, log="pods.log", sure=900)
        hedef = ["-workspace", str(project / "Unity-iPhone.xcworkspace")]
    else:
        hedef = ["-project", str(project / "Unity-iPhone.xcodeproj")]
    arsiv = work / "YediSancak.xcarchive"
    run(["xcodebuild", *hedef, "-scheme", "Unity-iPhone", "-configuration", "Release",
         "-destination", "generic/platform=iOS", "-archivePath", str(arsiv), "-derivedDataPath", str(work / "DerivedData"),
         "CODE_SIGNING_ALLOWED=NO", "CODE_SIGNING_REQUIRED=NO", "CODE_SIGN_IDENTITY=", "archive"],
        work, cwd=project, env=env, log="xcodebuild.log", sure=45 * 60)  # iş sınırı 60 dk: günlük şifrelenip yüklenebilsin

    apps = list((arsiv / "Products/Applications").glob("*.app"))
    require(len(apps) == 1, "arşivde tek .app olmalı", apps)
    mimari = {}
    for ad in (UYGULAMA, "Frameworks/UnityFramework.framework/UnityFramework"):
        mimari[ad] = run(["xcrun", "lipo", "-archs", str(apps[0] / ad)], work, env=env).split()
    require(all(m == ["arm64"] for m in mimari.values()), "uygulama yalnız arm64 olmalı", mimari)

    ipa = work / f"yedisancak-{surum}-{yapi}-imzasiz.ipa"
    ipa_paketle(apps[0], ipa)
    paket = ipa_denetle(ipa, surum, yapi)
    kanit = {"releaseTag": etiket, "exportZipSha256": sha, "ciCommit": os.environ.get("GITHUB_SHA"),
             "runId": os.environ.get("GITHUB_RUN_ID"), "bundleId": BUNDLE, "version": surum, "build": yapi,
             "ipa": ipa.name, "ipaSha256": sha_file(ipa), "ipaBytes": ipa.stat().st_size, "appFileCount": paket["dosya"],
             "architectures": ["arm64"], "distributionSigned": False,
             "buildId": ozet["build_id"], "xcode": paket["xcode"], "xcodeBuild": paket["xcodeYapi"], "sdk": paket["sdk"]}
    # Denetimi geçmeyen paket teslim edilmez: IPA ve kanıt ancak burada çıktıya girer.
    shutil.move(str(ipa), str(out / ipa.name))
    (out / "kanit.json").write_text(json.dumps(kanit, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print("IPA hazır:", kanit["ipaBytes"], "bayt,", kanit["appFileCount"], "dosya", flush=True)


def cikti_sifrele(root, work, out, parola):
    for g in sorted(work.glob("*.log")):
        shutil.copy(g, out / g.name)
    tar = root / "cikti.tar"
    with tarfile.open(tar, "w") as t:
        t.add(out, arcname="unsigned-output")
    sifre(tar, root / CIKTI_NAME, parola)
    tar.unlink()


def main():
    parola, gh_token = os.environ.pop("CIKTI_PAROLA", ""), os.environ.pop("GH_TOKEN", "")
    os.environ.pop("GITHUB_TOKEN", None)
    root = Path.cwd()
    work, out = root / "work", root / "unsigned-output"
    try:
        require(sys.platform == "darwin" and os.environ.get("GITHUB_ACTIONS") == "true", "yalnız GitHub Mac koşucusunda çalışır")
        require(len(parola) >= 32, "CIKTI_PAROLA gizli değişkeni yok ya da 32 karakterden kısa")
        girdi = [os.environ.get("YS_" + k, "") for k in ("RELEASE_TAG", "VERSION", "BUILD", "EXPORT_SHA256")]
        girdi[3] = girdi[3].lower()
        surum_denetle(*girdi)
        url = os.environ.pop("YS_GIRDI_URL", "").strip()
        require(not url or GIRDI_ADRESI.fullmatch(url) is not None, "girdi_url biçimi")
        work.mkdir()
        out.mkdir()
    except Hata as h:
        print("HATA: " + h.mesaj, file=sys.stderr)
        return 1
    sonuc = 1
    try:
        derle(work, out, *girdi, parola, gh_token, url)
        sonuc = 0
    except Hata as h:
        ayrinti_yaz(work, f"HATA: {h.mesaj}\n{h.ayrinti}\n{traceback.format_exc()}")
        print("HATA: " + h.mesaj + " (ayrıntı şifreli çıktıda)", file=sys.stderr)
    except Exception:
        ayrinti_yaz(work, traceback.format_exc())
        print("HATA: beklenmeyen durum (ayrıntı şifreli çıktıda)", file=sys.stderr)
    try:
        cikti_sifrele(root, work, out, parola)
    except Exception:
        print("HATA: çıktı şifrelenemedi, yüklenecek dosya yok", file=sys.stderr)
        return 1
    return sonuc


if __name__ == "__main__":
    sys.exit(main())
