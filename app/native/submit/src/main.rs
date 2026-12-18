//! Private Windows hand-in utility. No network or Office automation.
#![forbid(unsafe_code)]

use sha2::{Digest, Sha256};
use std::collections::BTreeSet;
use std::error::Error;
use std::fs::{self, File, OpenOptions};
use std::io::{self, Read, Write};
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::thread;
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};
use zip::{write::SimpleFileOptions, CompressionMethod, ZipArchive, ZipWriter};

type Result<T> = std::result::Result<T, Box<dyn Error>>;
const SOURCES: &str = include_str!("../source-files.txt");
const GUEST_ART: &str = "app/static/booth";
const INTRO: &str = "README.md";
const PRESENTATION: [&str; 4] = [
    "01_본선_기획서.pdf",
    "12_시연영상_2분_한영.mp4",
    "03_나이트릴레이_발표자료.pdf",
    "03_나이트릴레이_발표자료.pptx",
];
const SOURCE_ZIP: &str = "나이트릴레이_코드와_데이터.zip";
const ALL_ZIP: &str = "나이트릴레이_일괄자료.zip";

#[derive(Debug, Clone)]
struct Input {
    path: PathBuf,
    entry: String,
    sha: [u8; 32],
    len: u64,
}

fn safe_name(name: &str) -> bool {
    !name.contains(['\\', ':', '\0', '*', '?', '"', '<', '>', '|'])
        && name.split('/').all(|part| {
            !part.is_empty()
                && !part.starts_with(['.', '~'])
                && part.trim() == part
                && !part.ends_with('.')
                && !part.chars().any(char::is_control)
        })
}

fn extra_art(name: &str) -> bool {
    safe_name(name)
        && !name.contains('/')
        && matches!(
            name.rsplit_once('.').map(|(_, extension)| extension),
            Some("png" | "webp" | "woff2" | "svg" | "css" | "jpg" | "jpeg" | "avif")
        )
}

fn check(condition: bool, message: impl Into<String>) -> Result<()> {
    if condition {
        Ok(())
    } else {
        Err(message.into().into())
    }
}

fn digest(reader: &mut impl Read) -> Result<([u8; 32], u64)> {
    let mut h = Sha256::new();
    let mut count = 0;
    let mut buffer = [0u8; 32 * 1024];
    loop {
        let n = reader.read(&mut buffer)?;
        if n == 0 {
            break;
        }
        count += n as u64;
        h.update(&buffer[..n]);
    }
    Ok((h.finalize().into(), count))
}

fn inside(root: &Path, rel: &str) -> Result<PathBuf> {
    check(safe_name(rel), "파일 이름을 확인해 주세요.")?;
    let mut target = root.to_owned();
    for component in rel.split('/') {
        target.push(component);
        let meta = fs::symlink_metadata(&target).map_err(|e| {
            io::Error::new(
                e.kind(),
                format!("필요한 파일을 확인해 주세요. {rel} ({e})"),
            )
        })?;
        check(
            !meta.file_type().is_symlink(),
            "바로가기와 심볼릭 링크를 넣을 수 없습니다.",
        )?;
        if meta.is_dir() {
            check(
                target.canonicalize()? == target,
                "연결된 폴더를 제외해 주세요.",
            )?;
        }
    }
    let absolute = target.canonicalize()?;
    check(absolute.starts_with(root), "준비 폴더 밖의 파일입니다.")?;
    Ok(absolute)
}

fn item(root: &Path, rel: &str, entry: &str) -> Result<Input> {
    check(safe_name(entry), "잘못된 압축 항목입니다.")?;
    let path = inside(root, rel)?;
    check(path.is_file(), format!("파일이 없습니다. {rel}"))?;
    let (sha, len) = digest(&mut File::open(&path)?)?;
    check(
        len > 0 || rel.ends_with("/__init__.py"),
        format!("빈 파일입니다. {rel}"),
    )?;
    Ok(Input {
        path,
        entry: entry.to_owned(),
        sha,
        len,
    })
}

fn sources(root: &Path) -> Result<Vec<Input>> {
    let mut set = BTreeSet::new();
    let mut files = vec![item(root, INTRO, "README.md")?];
    // This manifest is compiled, so changing a text file cannot expand the export scope.
    for name in SOURCES.lines() {
        check(
            set.insert(name.to_lowercase()),
            "코드 파일 목록이 중복됐습니다.",
        )?;
        files.push(item(root, name, name)?);
    }
    if root.join(GUEST_ART).try_exists()? {
        let dir = inside(root, GUEST_ART)?;
        for file in fs::read_dir(dir)? {
            let filename = file?
                .file_name()
                .into_string()
                .map_err(|_| "파일명 인코딩 오류")?;
            check(
                extra_art(&filename),
                "app/static/booth에는 제출할 이미지, 웹폰트, CSS 파일만 두세요.",
            )?;
            let rel = format!("{GUEST_ART}/{filename}");
            check(
                set.insert(rel.to_lowercase()),
                "추가 파일의 이름이 중복됩니다.",
            )?;
            files.push(item(root, &rel, &rel)?);
        }
    }
    files.sort_by(|a, b| a.entry.cmp(&b.entry));
    Ok(files)
}

fn fresh(path: &Path) -> Result<File> {
    Ok(OpenOptions::new().write(true).create_new(true).open(path)?)
}

fn verify(file: &mut impl Read, original: &Input) -> Result<()> {
    let (sha, len) = digest(file)?;
    check(
        len == original.len && sha == original.sha,
        format!(
            "제작 도중 내용이 바뀌었습니다. 저장한 뒤 다시 실행하세요. {}",
            original.entry
        ),
    )
}

fn make_zip(destination: &Path, folder: &str, files: &[Input]) -> Result<()> {
    let mut output = ZipWriter::new(fresh(destination)?);
    for f in files {
        let method = if f.entry.ends_with(".mp4") || f.entry.ends_with(".zip") {
            CompressionMethod::Stored
        } else {
            CompressionMethod::Deflated
        };
        output.start_file(
            format!("{folder}/{}", f.entry),
            SimpleFileOptions::default().compression_method(method),
        )?;
        io::copy(&mut File::open(&f.path)?, &mut output)?;
    }
    output.finish()?.sync_all()?;
    let mut archive = ZipArchive::new(File::open(destination)?)?;
    check(archive.len() == files.len(), "압축 항목 수 불일치")?;
    for (i, f) in files.iter().enumerate() {
        let mut row = archive.by_index(i)?;
        check(
            row.name() == format!("{folder}/{}", f.entry),
            "압축 경로 불일치",
        )?;
        verify(&mut row, f)?;
    }
    Ok(())
}

fn python(root: &Path) -> Result<PathBuf> {
    for path in ["runtime/python.exe", "app/.venv/Scripts/python.exe"] {
        let file = root.join(path);
        if file.is_file() {
            return Ok(file);
        }
    }
    Err("동봉 실행 환경을 찾지 못했습니다. 오프라인 ZIP 전체를 풀어 주세요.".into())
}

fn run_tests(root: &Path) -> Result<()> {
    let mut cmd = Command::new(python(root)?);
    cmd.current_dir(root)
        .args([
            "-B",
            "-s",
            "-X",
            "utf8",
            "-m",
            "pytest",
            "app/tests",
            "-q",
            "-p",
            "no:cacheprovider",
            "--tb=short",
        ])
        .env("PYTEST_DISABLE_PLUGIN_AUTOLOAD", "1")
        .env("OPENBLAS_NUM_THREADS", "1")
        .env("PYTHONDONTWRITEBYTECODE", "1")
        .env("PYTHONUTF8", "1")
        .env("PUBLIC_BASE_URL", "")
        .env("NIGHT_RELAY_DB", "")
        .env("DEFAULT_HOLD_TTL_SEC", "")
        .env_remove("PYTHONHOME")
        .env_remove("PYTHONPATH")
        .env_remove("PYTEST_ADDOPTS")
        .stdin(Stdio::null());
    let mut child = cmd.spawn()?;
    let until = Instant::now() + Duration::from_secs(600);
    loop {
        match child.try_wait() {
            Ok(Some(status)) => {
                return check(
                    status.success(),
                    "기능 시험에서 문제가 발견됐어요. 기존 제출 후보는 그대로 두었습니다.",
                )
            }
            Ok(None) if Instant::now() < until => thread::sleep(Duration::from_millis(120)),
            other => {
                let _ = child.kill();
                let _ = child.wait();
                return Err(other
                    .err()
                    .map_or_else(
                        || "기능 시험이 10분 안에 끝나지 않았습니다.".into(),
                        |e| e.to_string(),
                    )
                    .into());
            }
        }
    }
}

fn attempt_dir(parent: &Path) -> Result<PathBuf> {
    let stamp = SystemTime::now().duration_since(UNIX_EPOCH)?.as_millis();
    let t = parent.join(format!("검사중-{stamp}-{}", std::process::id()));
    fs::create_dir(&t)?;
    Ok(t)
}

fn finish(parent: &Path, work: &Path) -> Result<PathBuf> {
    // The folder was created beside the final path. Never move or replace an existing candidate.
    check(
        work.parent() == Some(parent) && work.is_dir(),
        "임시 폴더 위치 불일치",
    )?;
    for number in 1..=9999 {
        let final_dir = parent.join(format!("준비본_{number:04}"));
        if final_dir.try_exists()? {
            continue;
        }
        match fs::rename(work, &final_dir) {
            Ok(()) => return Ok(final_dir),
            Err(e) if e.kind() == io::ErrorKind::AlreadyExists => continue,
            Err(e) => return Err(e.into()),
        }
    }
    Err("다른 폴더에 오프라인 ZIP을 새로 풀어 주세요.".into())
}

fn prepare(root: &Path) -> Result<PathBuf> {
    let source = sources(root)?;
    let media = PRESENTATION
        .iter()
        .map(|name| item(root, &format!("06_본선_실전/{name}"), name))
        .collect::<Result<Vec<_>>>()?;
    println!("1/3   현재 파일로 기능을 시험합니다.");
    run_tests(root)?;
    println!("2/3   발표 자료와 코드 묶음을 분리해 저장합니다.");
    let folder = root.join("제출준비");
    if !folder.try_exists()? {
        fs::create_dir(&folder)?;
    }
    let parent = inside(root, "제출준비")?;
    let work = attempt_dir(&parent)?;
    let mut bundle = Vec::new();
    for source_file in &media {
        let copy = work.join(&source_file.entry);
        let mut dest = fresh(&copy)?;
        io::copy(&mut File::open(&source_file.path)?, &mut dest)?;
        dest.sync_all()?;
        drop(dest);
        verify(&mut File::open(&copy)?, source_file)?;
        bundle.push(Input {
            path: copy,
            ..source_file.clone()
        });
    }
    make_zip(&work.join(SOURCE_ZIP), "나이트릴레이_소스", &source)?;
    bundle.push(item(&work, SOURCE_ZIP, SOURCE_ZIP)?);
    println!("3/3   압축을 다시 읽고 각 파일의 SHA-256을 대조합니다.");
    make_zip(&work.join(ALL_ZIP), "나이트릴레이", &bundle)?;
    bundle.push(item(&work, ALL_ZIP, ALL_ZIP)?);
    let mut manifest = fresh(&work.join("00_파일확인.txt"))?;
    writeln!(manifest,"\u{FEFF}나이트 릴레이 · 제출 후보\r\n운영진 지정 항목만 선택하세요. 자동 전송은 하지 않습니다.")?;
    writeln!(manifest,"일괄자료 ZIP에는 아래 네 발표 파일과 코드 ZIP이 들어 있습니다. Windows 실행본은 별도입니다.")?;
    writeln!(
        manifest,
        "기능 시험 통과 · 코드 ZIP {}개 항목 대조 · SHA-256\r\n",
        source.len()
    )?;
    for entry in &bundle {
        writeln!(manifest, "{}   {} bytes", entry.entry, entry.len)?;
        for byte in entry.sha {
            write!(manifest, "{byte:02x}")?
        }
        writeln!(manifest, "\r\n")?;
    }
    manifest.sync_all()?;
    drop(manifest);
    for f in source.iter().chain(media.iter()) {
        verify(&mut File::open(&f.path)?, f)?;
    }
    finish(&parent, &work)
}

fn run() -> Result<()> {
    let exe = std::env::current_exe()?;
    let root = exe
        .ancestors()
        .nth(3)
        .ok_or("잘못된 도구 경로입니다.")?
        .canonicalize()?;
    let folder = prepare(&root)?;
    println!(
        "\n완료   제출준비\\{}",
        folder
            .file_name()
            .ok_or("잘못된 출력 폴더")?
            .to_string_lossy()
    );
    println!("원본과 이전 준비본을 유지했습니다. 현장 형식에 맞춰 제출 파일을 선택하세요.");
    Ok(())
}
fn main() {
    if let Err(e) = run() {
        eprintln!("\n준비 중단   {e}");
        std::process::exit(1)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn allowlist_is_private_and_minimal() {
        let mut distinct = BTreeSet::new();
        for path in SOURCES.lines() {
            assert!(safe_name(path) && distinct.insert(path.to_lowercase()));
            assert!(
                path.starts_with("app/")
                    || path.starts_with("06_본선_실전/")
                    || path.ends_with(".cmd")
            );
            assert!(
                !path.contains("/local/")
                    && !path.contains("/target/")
                    && !path.ends_with(".db")
                    && !path.ends_with(".exe")
            );
            assert!(
                !path.contains("인계") && !path.contains("참석회신") && !path.contains("CLAUDE")
            );
        }
        for must in [
            "app/README.md",
            "app/data/receipt_replay.json",
            "app/static/atlas.json",
            "app/tests/test_field.py",
            "app/native/submit/src/main.rs",
        ] {
            assert!(distinct.contains(&must.to_lowercase()), "{must}")
        }
    }
    #[test]
    fn art_cannot_enlarge_the_file_scope() {
        for input in ["a.png", "카페 그림.webp", "표제.woff2", "screen.css"] {
            assert!(extra_art(input))
        }
        for input in [
            "",
            ".env",
            ".env.png",
            "~$draft.png",
            "..",
            "/private.png",
            "..\\p.png",
            "a/b.jpg",
            "claim.db",
            "C:folder.png",
            "x.exe",
            "private.key",
            "a.webp:ads",
            "a/../x.png",
            "a.png ",
        ] {
            assert!(!extra_art(input), "{input}");
        }
    }
    #[test]
    fn detects_same_size_replacement() {
        let (sha, len) = digest(&mut &b"original"[..]).unwrap();
        let input = Input {
            path: "unused".into(),
            entry: "check".into(),
            sha,
            len,
        };
        assert!(verify(&mut &b"original"[..], &input).is_ok());
        assert!(verify(&mut &b"modified"[..], &input).is_err());
    }
}
