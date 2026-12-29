use std::process::{Child, Command, Stdio};
#[cfg(unix)]
use std::time::{Duration, Instant};

#[cfg(target_os = "windows")]
pub const CREATE_NO_WINDOW: u32 = 0x0800_0000;

/// Apply platform-specific headless flags so spawned processes never open a console window.
/// On Unix the child is placed in its own process group so terminate_tree can signal
/// the worker and every descendant it spawned.
pub fn configure_headless(cmd: &mut Command) {
    cmd.stdin(Stdio::null());
    #[cfg(target_os = "windows")]
    {
        use std::os::windows::process::CommandExt;
        cmd.creation_flags(CREATE_NO_WINDOW);
    }
    #[cfg(unix)]
    {
        use std::os::unix::process::CommandExt;
        cmd.process_group(0);
    }
}

/// Wrapper around a supervised child process with reliable process-tree termination.
pub struct SupervisedChild {
    child: Child,
    pid: u32,
    terminated: bool,
}

impl SupervisedChild {
    pub fn spawn(mut cmd: Command) -> Result<Self, String> {
        configure_headless(&mut cmd);
        let child = cmd
            .spawn()
            .map_err(|e| format!("failed to spawn supervised process: {}", e))?;
        let pid = child.id();
        Ok(Self {
            child,
            pid,
            terminated: false,
        })
    }

    pub fn pid(&self) -> u32 {
        self.pid
    }

    /// Non-blocking check for child exit status. Returns Ok(Some(code)) if exited, Ok(None) if still running.
    pub fn try_exit_code(&mut self) -> Result<Option<Option<i32>>, String> {
        self.child
            .try_wait()
            .map(|opt| opt.map(|status| status.code()))
            .map_err(|e| format!("failed to poll child process {}: {}", self.pid, e))
    }

    /// Terminate the child process and its entire descendant process tree.
    pub fn terminate_tree(&mut self) -> Result<(), String> {
        if self.terminated {
            return Ok(());
        }

        // A reaped PID can be reused. Never signal a process group after the
        // supervised child has already exited.
        match self.child.try_wait() {
            Ok(Some(_)) => {
                self.terminated = true;
                return Ok(());
            }
            Ok(None) => {}
            Err(err) => {
                return Err(format!(
                    "failed to poll child process {} before terminate: {}",
                    self.pid, err
                ));
            }
        }

        #[cfg(target_os = "windows")]
        {
            let mut tk = Command::new("taskkill.exe");
            configure_headless(&mut tk);
            let _ = tk
                .arg("/PID")
                .arg(self.pid.to_string())
                .arg("/T")
                .arg("/F")
                .stdout(Stdio::null())
                .stderr(Stdio::null())
                .status();
        }

        #[cfg(unix)]
        {
            signal_process_group(self.pid, "TERM");
            let deadline = Instant::now() + Duration::from_millis(400);
            while Instant::now() < deadline {
                match self.child.try_wait() {
                    Ok(Some(_)) => break,
                    Ok(None) => std::thread::sleep(Duration::from_millis(20)),
                    Err(_) => break,
                }
            }
            signal_process_group(self.pid, "KILL");
        }

        let _ = self.child.kill();
        let _ = self.child.wait();
        self.terminated = true;
        Ok(())
    }
}

impl Drop for SupervisedChild {
    fn drop(&mut self) {
        if !self.terminated {
            let _ = self.terminate_tree();
        }
    }
}

#[cfg(unix)]
fn signal_process_group(pid: u32, signal: &str) {
    // procps-ng kill treats "-PID" as an option unless "--" ends option parsing.
    let _ = Command::new("kill")
        .arg(format!("-{}", signal))
        .arg("--")
        .arg(format!("-{}", pid))
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .status();
}
