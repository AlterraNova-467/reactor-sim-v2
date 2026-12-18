use reactor_sim_v2::solver_runner::path_translation::{windows_to_wsl, wsl_to_windows};

#[test]
fn path_translation_drive_letters_and_spaces() {
    let win = r"C:\Users\drewm\Projects\Reactor Sim v2\jobs\run-01";
    let wsl = windows_to_wsl(win).expect("translate C: path with spaces");
    assert_eq!(wsl, "/mnt/c/Users/drewm/Projects/Reactor Sim v2/jobs/run-01");

    let back = wsl_to_windows(&wsl).expect("roundtrip to Windows");
    assert_eq!(back, win);
}

#[test]
fn path_translation_lowercase_drive_and_forward_slashes() {
    let wsl = windows_to_wsl("d:/Data Sets/OpenMC/cross_sections.xml")
        .expect("translate lowercase d: with forward slashes");
    assert_eq!(wsl, "/mnt/d/Data Sets/OpenMC/cross_sections.xml");

    let back = wsl_to_windows(&wsl).expect("roundtrip d:");
    assert_eq!(back, r"D:\Data Sets\OpenMC\cross_sections.xml");
}

#[test]
fn path_translation_trailing_slashes_and_drive_roots() {
    assert_eq!(windows_to_wsl(r"C:\").unwrap(), "/mnt/c");
    assert_eq!(windows_to_wsl(r"C:\jobs\run-2\").unwrap(), "/mnt/c/jobs/run-2");
    assert_eq!(wsl_to_windows("/mnt/c").unwrap(), r"C:\");
    assert_eq!(wsl_to_windows("/mnt/c/").unwrap(), r"C:\");
    assert_eq!(
        wsl_to_windows("/mnt/e/sim/jobs/run-3/").unwrap(),
        r"E:\sim\jobs\run-3"
    );
}

#[test]
fn path_translation_extended_length_prefix() {
    let ext = r"\\?\C:\Users\drewm\Projects\Reactor Sim v2\jobs\run-ext";
    let wsl = windows_to_wsl(ext).expect("translate extended-length path");
    assert_eq!(wsl, "/mnt/c/Users/drewm/Projects/Reactor Sim v2/jobs/run-ext");
}

#[test]
fn path_translation_rejects_unc_and_invalid_paths() {
    assert!(windows_to_wsl(r"\\server\share\jobs").is_err());
    assert!(windows_to_wsl(r"\\?\UNC\server\share\jobs").is_err());
    assert!(windows_to_wsl("//server/share/jobs").is_err());
    assert!(windows_to_wsl("relative/path").is_err());
    assert!(windows_to_wsl("C:relative").is_err());
    assert!(wsl_to_windows("/home/drewm/file.txt").is_err());
    assert!(wsl_to_windows("/mnt/12/file.txt").is_err());
}
