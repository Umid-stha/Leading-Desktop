#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::fs;
use std::path::PathBuf;
use std::time::{SystemTime, UNIX_EPOCH};

use serde::Serialize;
use tauri::Manager;

#[derive(Debug, Serialize)]
#[serde(rename_all = "camelCase")]
struct FileInfo {
    path: String,
    name: String,
    size: u64,
}

#[tauri::command]
fn file_info(path: String) -> Result<FileInfo, String> {
    let file = PathBuf::from(&path);
    let metadata = fs::metadata(&file)
        .map_err(|err| format!("Could not read file metadata: {err}"))?;
    if !metadata.is_file() {
        return Err("Selected path is not a file".to_string());
    }
    let name = file
        .file_name()
        .map(|value| value.to_string_lossy().to_string())
        .unwrap_or_else(|| "file".to_string());
    Ok(FileInfo {
        path: file.to_string_lossy().to_string(),
        name,
        size: metadata.len(),
    })
}

fn safe_name(name: &str) -> String {
    let cleaned: String = name
        .chars()
        .map(|ch| {
            if ch.is_ascii_alphanumeric() || ch == '.' || ch == '-' || ch == '_' {
                ch
            } else {
                '_'
            }
        })
        .collect();
    if cleaned.is_empty() {
        "upload".to_string()
    } else {
        cleaned
    }
}

#[tauri::command]
fn write_temp_file(app: tauri::AppHandle, name: String, bytes: Vec<u8>) -> Result<FileInfo, String> {
    let uploads_dir = app
        .path()
        .app_data_dir()
        .map_err(|err| format!("Could not resolve app data directory: {err}"))?
        .join("uploads");
    fs::create_dir_all(&uploads_dir)
        .map_err(|err| format!("Could not create uploads directory: {err}"))?;

    let timestamp = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map_err(|err| format!("System clock error: {err}"))?
        .as_millis();
    let file_name = format!("{timestamp}-{}", safe_name(&name));
    let path = uploads_dir.join(&file_name);

    fs::write(&path, &bytes).map_err(|err| format!("Could not save uploaded file: {err}"))?;

    Ok(FileInfo {
        path: path.to_string_lossy().to_string(),
        name,
        size: bytes.len() as u64,
    })
}

#[tauri::command]
fn open_path(path: String) -> Result<(), String> {
    #[cfg(target_os = "windows")]
    {
        std::process::Command::new("cmd")
            .args(["/C", "start", "", &path])
            .spawn()
            .map_err(|err| format!("Could not open file: {err}"))?;
    }
    #[cfg(not(target_os = "windows"))]
    {
        std::process::Command::new("xdg-open")
            .arg(&path)
            .spawn()
            .map_err(|err| format!("Could not open file: {err}"))?;
    }
    Ok(())
}

fn main() {
    tauri::Builder::default()
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_process::init())
        .plugin(tauri_plugin_shell::init())
        .plugin(tauri_plugin_updater::Builder::new().build())
        .invoke_handler(tauri::generate_handler![file_info, write_temp_file, open_path])
        .run(tauri::generate_context!())
        .expect("error while running Leading Desktop");
}
