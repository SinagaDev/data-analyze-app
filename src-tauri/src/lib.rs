use fs2::FileExt;
use serde::Serialize;
use serde_json::Value;
use std::{
    fs,
    fs::File,
    io::{Read, Write},
    net::{SocketAddr, TcpStream},
    path::PathBuf,
    sync::{mpsc, Mutex},
    thread,
    time::{Duration, Instant},
};
use tauri::{Emitter, Manager, State};
use tauri_plugin_shell::{
    process::{CommandChild, CommandEvent},
    ShellExt,
};

#[derive(Default)]
struct ServiceState {
    base_url: Option<String>,
    token: Option<String>,
    child: Option<CommandChild>,
    instance_lock: Option<File>,
    allow_exit: bool,
}

#[derive(Serialize)]
struct ServiceBootstrap {
    base_url: String,
    token: String,
}

#[tauri::command]
fn local_service(state: State<'_, Mutex<ServiceState>>) -> Result<ServiceBootstrap, String> {
    let state = state
        .lock()
        .map_err(|_| "Status layanan tidak tersedia".to_string())?;
    Ok(ServiceBootstrap {
        base_url: state.base_url.clone().ok_or("Layanan lokal belum siap")?,
        token: state.token.clone().ok_or("Layanan lokal belum siap")?,
    })
}

#[tauri::command]
fn confirm_exit(
    app: tauri::AppHandle,
    state: State<'_, Mutex<ServiceState>>,
) -> Result<(), String> {
    let mut state = state
        .lock()
        .map_err(|_| "Status layanan tidak tersedia".to_string())?;
    state.allow_exit = true;
    drop(state);
    app.exit(0);
    Ok(())
}

#[tauri::command]
fn prepare_update(state: State<'_, Mutex<ServiceState>>) -> Result<(), String> {
    let mut state = state
        .lock()
        .map_err(|_| "Status layanan tidak tersedia".to_string())?;
    if let Some(child) = state.child.take() {
        child.kill().map_err(|error| {
            format!("Layanan lokal tidak dapat dihentikan sebelum update: {error}")
        })?;
    }
    state.instance_lock.take();
    state.allow_exit = true;
    Ok(())
}

fn acquire_instance_lock(path: &PathBuf) -> Result<File, String> {
    use std::fs::OpenOptions;
    let file = OpenOptions::new()
        .read(true)
        .write(true)
        .create(true)
        .open(path)
        .map_err(|error| format!("Tidak dapat membuka kunci sesi lokal: {error}"))?;
    file.try_lock_exclusive()
        .map_err(|_| "Nominatif Analyst sudah berjalan untuk akun ini.".to_string())?;
    Ok(file)
}

pub fn run() {
    tauri::Builder::default()
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_shell::init())
        .plugin(tauri_plugin_updater::Builder::new().build())
        .plugin(tauri_plugin_process::init())
        .manage(Mutex::new(ServiceState::default()))
        .on_menu_event(|app, event| {
            if event.id().as_ref() == "safe-quit" {
                let _ = app.emit("app-exit-requested", ());
            }
        })
        .invoke_handler(tauri::generate_handler![
            local_service,
            confirm_exit,
            prepare_update
        ])
        .setup(|app| {
            #[cfg(target_os = "macos")]
            {
                use tauri::menu::{Menu, MenuItem};
                let menu = Menu::default(app.handle())?;
                if let Some(app_menu) = menu
                    .items()?
                    .first()
                    .and_then(|item| item.as_submenu())
                    .cloned()
                {
                    for item in app_menu.items()? {
                        if let Some(quit) = item.as_predefined_menuitem() {
                            if quit.text().is_ok_and(|text| text.starts_with("Quit")) {
                                app_menu.remove(quit)?;
                            }
                        }
                    }
                    let quit = MenuItem::with_id(
                        app,
                        "safe-quit",
                        "Quit Nominatif Analyst",
                        true,
                        Some("Cmd+Q"),
                    )?;
                    app_menu.append(&quit)?;
                    app.set_menu(menu)?;
                }
            }
            println!("Memulai layanan analisis dan database lokal...");
            let data_dir = app.path().app_data_dir()?;
            fs::create_dir_all(&data_dir)?;
            #[cfg(unix)]
            {
                use std::os::unix::fs::PermissionsExt;
                fs::set_permissions(&data_dir, fs::Permissions::from_mode(0o700))?;
            }
            let lock_path = data_dir.join("instance.lock");
            let instance_lock = acquire_instance_lock(&lock_path).map_err(std::io::Error::other)?;
            let token = session_token()?;
            let (events, child) = app
                .shell()
                .sidecar("nominatif-desktop-service")?
                .set_process_group(true)
                .env("NOMINATIF_DATA_DIR", data_dir.to_string_lossy().as_ref())
                .env("NOMINATIF_SESSION_TOKEN", &token)
                .env("NOMINATIF_PORT", "0")
                .spawn()?;
            let (tx, rx) = mpsc::sync_channel::<Result<(u16, String), String>>(1);
            tauri::async_runtime::spawn(async move {
                let mut events = events;
                let mut handshake_sender = Some(tx);
                while let Some(event) = events.recv().await {
                    match event {
                        CommandEvent::Stdout(line) => {
                            if let (Some(sender), Ok(handshake)) = (
                                handshake_sender.as_ref(),
                                serde_json::from_slice::<Value>(&line),
                            ) {
                                if let (Some(port), Some(instance_id)) = (
                                    handshake["port"].as_u64(),
                                    handshake["instance_id"].as_str(),
                                ) {
                                    let _ = sender.send(Ok((port as u16, instance_id.to_string())));
                                    handshake_sender = None;
                                }
                            }
                        }
                        CommandEvent::Stderr(line) => {
                            eprintln!("[layanan lokal] {}", String::from_utf8_lossy(&line));
                        }
                        CommandEvent::Terminated(payload) => {
                            eprintln!("Layanan lokal berhenti ({:?}).", payload.code);
                            if let Some(sender) = handshake_sender.take() {
                                let _ = sender.send(Err(format!(
                                    "Layanan analisis berhenti saat startup ({:?}).",
                                    payload.code
                                )));
                            }
                            break;
                        }
                        _ => {}
                    }
                }
            });
            let (port, instance_id) = match rx.recv_timeout(Duration::from_secs(20)) {
                Ok(Ok(handshake)) => handshake,
                Ok(Err(error)) => {
                    let _ = child.kill();
                    return Err(std::io::Error::other(error).into());
                }
                Err(_) => {
                    let _ = child.kill();
                    return Err(std::io::Error::new(
                        std::io::ErrorKind::TimedOut,
                        "Layanan analisis tidak memberi sinyal siap dalam 20 detik",
                    )
                    .into());
                }
            };
            if let Err(error) = wait_for_service(port, &instance_id) {
                let _ = child.kill();
                return Err(error.into());
            }
            println!("Layanan dan database lokal siap di 127.0.0.1:{port}.");
            let state = app.state::<Mutex<ServiceState>>();
            let mut state = state
                .lock()
                .map_err(|_| std::io::Error::other("Status layanan tidak tersedia"))?;
            state.base_url = Some(format!("http://127.0.0.1:{port}"));
            state.token = Some(token);
            state.child = Some(child);
            state.instance_lock = Some(instance_lock);
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("gagal membuat aplikasi desktop")
        .run(|app, event| match event {
            tauri::RunEvent::ExitRequested { api, .. } => {
                let allowed = app
                    .try_state::<Mutex<ServiceState>>()
                    .and_then(|state| state.lock().ok().map(|state| state.allow_exit))
                    .unwrap_or(false);
                if !allowed {
                    api.prevent_exit();
                    let _ = app.emit("app-exit-requested", ());
                }
            }
            tauri::RunEvent::Exit => {
                if let Some(state) = app.try_state::<Mutex<ServiceState>>() {
                    if let Ok(mut state) = state.lock() {
                        if let Some(child) = state.child.take() {
                            let _ = child.kill();
                        }
                        state.instance_lock.take();
                    }
                }
            }
            _ => {}
        });
}

fn session_token() -> Result<String, Box<dyn std::error::Error>> {
    let mut bytes = [0_u8; 32];
    getrandom::fill(&mut bytes).map_err(|error| std::io::Error::other(error.to_string()))?;
    Ok(bytes.iter().map(|byte| format!("{byte:02x}")).collect())
}

fn wait_for_service(port: u16, instance_id: &str) -> Result<(), String> {
    let address = SocketAddr::from(([127, 0, 0, 1], port));
    let deadline = Instant::now() + Duration::from_secs(20);
    while Instant::now() < deadline {
        if let Ok(mut stream) = TcpStream::connect_timeout(&address, Duration::from_millis(300)) {
            let _ = stream.set_read_timeout(Some(Duration::from_millis(500)));
            let request = format!("GET /api/v1/health HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nConnection: close\r\n\r\n");
            if stream.write_all(request.as_bytes()).is_ok() {
                let mut response = String::new();
                if stream.read_to_string(&mut response).is_ok()
                    && response.starts_with("HTTP/1.1 200")
                    && response.contains(&format!("\"instance_id\":\"{instance_id}\""))
                {
                    return Ok(());
                }
            }
        }
        thread::sleep(Duration::from_millis(100));
    }
    Err(
        "Health check gagal: port bukan milik sidecar yang diluncurkan atau layanan tidak siap."
            .into(),
    )
}
