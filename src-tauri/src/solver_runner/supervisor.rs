use std::process::{Child, Command, Stdio};

#[cfg(target_os = "windows")]
pub const CREATE_NO_WINDOW: u32 = 0x0800_0000;

/// Apply platform-specific headless flags so spawned processes never open a console window.
pub fn configure_headless(cmd: &mut Command) {
    cmd.stdin(Stdio::null());
    #[cfg(target_os = "windows")]
    {
        use std::os::windows::process::CommandExt;
        cmd.creation_flags(CREATE_NO_WINDOW);
    }
}

/// Wrapper around a supervised child process with reliable process-tree termination.
pub struct SupervisedChild {
    child: Child,
    pid: u32,
}

impl SupervisedChild {
    pub fn spawn(mut cmd: Command) -> Result<Self, String> {
        configure_headless(&mut cmd);
        let child = cmd
            .spawn()
            .map_err(|e| format!("failed to spawn supervised process: {}", e))?;
        let pid = child.id();
        Ok(Self { child, pid })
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

        #[cfg(not(target_os = "windows"))]
        {
            let _ = Command::new("kill")
                .arg("-TERM")
                .arg(format!("-{}", self.pid))
                .stdout(Stdio::null())
                .stderr(Stdio::null())
                .status();
        }

        let _ = self.child.kill();
        let _ = self.child.wait();
        Ok(())
    }
}
