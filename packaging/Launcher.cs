using System;
using System.IO;
using System.IO.Compression;
using System.Drawing;
using System.Diagnostics;
using System.Reflection;
using System.Text;
using System.Windows.Forms;
using System.Threading.Tasks;
using System.Collections.Generic;
using System.Runtime.InteropServices;
using System.Linq;

[assembly: AssemblyTitle("交易行工具 · 自动适配版")]
[assembly: AssemblyProduct("Auction Adaptive")]
[assembly: AssemblyVersion("1.0.0.0")]

internal static class Bundle {
    internal static readonly string Root = Path.Combine(
        Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
        "AuctionAdaptive", "1.0.0-" + PackageId.Value);
    internal static string Python { get { return Path.Combine(Root,"runtime","python.exe"); } }

    internal static void Prepare() {
        string stamp = Path.Combine(Root,".ready");
        if (File.Exists(stamp) && File.ReadAllText(stamp) == PackageId.Value && File.Exists(Python)) return;
        string stage = Root + "-" + Guid.NewGuid().ToString("N");
        Directory.CreateDirectory(stage);
        foreach (var name in new string[]{"runtime.zip","app.zip"}) {
            using (Stream stream = Assembly.GetExecutingAssembly().GetManifestResourceStream(name))
            using (var archive = new ZipArchive(stream, ZipArchiveMode.Read)) {
                foreach (var e in archive.Entries) {
                    string dest = Path.GetFullPath(Path.Combine(stage,e.FullName));
                    if (!dest.StartsWith(stage + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase))
                        throw new InvalidDataException("包内路径无效");
                    Directory.CreateDirectory(Path.GetDirectoryName(dest));
                    if (e.Name.Length != 0) e.ExtractToFile(dest);
                }
            }
        }
        File.WriteAllText(Path.Combine(stage,".ready"),PackageId.Value);
        if (Directory.Exists(Root)) {
            if (File.Exists(stamp) && File.Exists(Python)) return;
            throw new IOException("运行环境不完整，请先将以下目录改名备份，再重新启动。\n" + Root);
        }
        try { Directory.Move(stage, Root); }
        catch (IOException) { if (!File.Exists(stamp) || !File.Exists(Python)) throw; }
    }

    internal static ProcessStartInfo Command(string args) {
        return new ProcessStartInfo(Python, "-I -B -X utf8 -m auction_sniper " + args) {
            WorkingDirectory = Root, UseShellExecute = false
        };
    }

    internal static int Verify() {
        Prepare();
        var info = Command("snipe-flow --rehearse");
        info.Arguments = "-I -B -X utf8 -m auction_sniper.packaged_test";
        info.CreateNoWindow = true;
        info.RedirectStandardOutput = true;
        info.RedirectStandardError = true;
        info.StandardOutputEncoding = new UTF8Encoding(false);
        info.StandardErrorEncoding = new UTF8Encoding(false);
        using (var p = Process.Start(info)) {
            Task<string> stdout = p.StandardOutput.ReadToEndAsync();
            Task<string> stderr = p.StandardError.ReadToEndAsync();
            p.WaitForExit();
            File.WriteAllText(Path.Combine(Root, "self-test.txt"), stdout.Result + "\n" + stderr.Result, Encoding.UTF8);
            return p.ExitCode;
        }
    }
}

internal sealed class Home : Form {
    private readonly Color text = Color.FromArgb(233,239,246);
    private readonly Color weak = Color.FromArgb(170,185,202);
    private readonly Color accent = Color.FromArgb(112,234,199);
    private readonly Color surface = Color.FromArgb(34,47,63);
    private Label status, extra;
    private ComboBox mode;
    private Button launch;
    private readonly List<Control> actions = new List<Control>();
    private bool busy;
    private bool runningLive;

    private Label Copy(string s, int x, int y, int w, int h, float size, Color c, bool bold=false) {
        Label l = new Label { Text=s, AutoSize=false, Bounds=new Rectangle(x,y,w,h), ForeColor=c,
            BackColor=Color.Transparent, Font=new Font("Microsoft YaHei UI",size,bold?FontStyle.Bold:FontStyle.Regular,GraphicsUnit.Pixel),
            TextAlign=ContentAlignment.MiddleLeft, UseMnemonic=false };
        Controls.Add(l);
        return l;
    }

    private Button ActionButton(string name, int x, int y, int width, bool main, EventHandler fn) {
        var b = new Button { Text=name, Bounds=new Rectangle(x,y,width,43),
            FlatStyle=FlatStyle.Flat, BackColor=main?accent:surface, ForeColor=main?BackColor:text,
            Font=new Font("Microsoft YaHei UI",15,FontStyle.Bold,GraphicsUnit.Pixel), Cursor=Cursors.Hand };
        b.FlatAppearance.BorderSize=0;
        b.Click+=fn; Controls.Add(b); actions.Add(b);
        return b;
    }

    internal Home() {
        Text="交易行工具   ·   自动适配版";
        BackColor=Color.FromArgb(15,24,36);
        AutoScaleMode=AutoScaleMode.None;
        ClientSize=new Size(642,490);
        StartPosition=FormStartPosition.CenterScreen;
        FormBorderStyle=FormBorderStyle.FixedSingle;
        MaximizeBox=false;
        Font=new Font("Microsoft YaHei UI",14,GraphicsUnit.Pixel);
        Copy("AUCTION   /   ADAPTIVE     1.0",32,20,455,24,13,accent,true);
        Copy("交易行工具",30,46,530,50,32,text,true);
        Copy("幕布按游戏窗口和所在屏幕自动适配。首次使用请先预览识别框。",32,100,585,28,15,weak);
        ActionButton("预览幕布",32,143,183,true,delegate { Run("overlay --snapshot --cards",false); });
        ActionButton("手动标定",229,143,181,false,delegate { Run("calibrate --live",false); });
        ActionButton("离线演练",424,143,186,false,delegate { Run("snipe-flow --rehearse",false); });
        Copy("运行方式",32,206,400,26,15,text,true);
        mode = new ComboBox { Bounds=new Rectangle(32,240,383,38), DropDownStyle=ComboBoxStyle.DropDownList,
            Font=new Font("Microsoft YaHei UI",17,GraphicsUnit.Pixel), FlatStyle=FlatStyle.Flat };
        mode.Items.AddRange(new object[]{"游戏内演练（不点击）","只打开购买弹窗","单轮购买","单轮连点","单轮连点并调整系统时间","循环连点","循环连点并调整系统时间"});
        Controls.Add(mode); actions.Add(mode);
        launch=ActionButton("开始演练",430,233,180,false,delegate { StartChoice(); });
        extra=Copy("",32,281,580,50,14,weak);
        mode.SelectedIndexChanged+=delegate {
            int i=mode.SelectedIndex;
            launch.Text=i==0?"开始演练":"确认运行…";
            extra.ForeColor=i==0?weak:Color.FromArgb(255,201,132);
            extra.Text=i==0?"仅识别游戏画面。F12 可随时停止。":
                (i==1?"会真实点击解锁按钮，不确认购买。":"会发送真实购买点击，可能消耗游戏货币。")+
                (i==4||i==6?"会临时调整整台电脑的系统时间。":"")+
                (i>=5?"\n持续循环，无累计金额上限。F12 急停。":"  F12 急停。");
        };
        mode.SelectedIndex=0;
        Copy("────────────────────────────────────────────────────",32,326,578,20,13,surface);
        status=Copy("正在准备运行环境…",32,350,578,52,14,accent);
        ActionButton("打开配置",32,420,180,false,delegate { Open("config"); });
        ActionButton("查看日志",229,420,181,false,delegate { Open("logs"); });
        ActionButton("打开记录",424,420,186,false,delegate { Open("recordings"); });
        double scale;
        using(var g=CreateGraphics()) scale=g.DpiX/96.0;
        Rectangle work=Screen.FromControl(this).WorkingArea;
        scale=Math.Min(scale,Math.Min((work.Width-40)/660.0,(work.Height-46)/530.0));
        if (Math.Abs(scale-1)>0.02) {
            Scale(new SizeF((float)scale,(float)scale));
            foreach(Control c in Controls) c.Font=new Font(c.Font.FontFamily,c.Font.Size*(float)scale,c.Font.Style,GraphicsUnit.Pixel);
        }
        SetBusy(true);
        Shown+=async delegate {
            try {
                await Task.Run((Action)Bundle.Prepare);
                if(!IsDisposed) {
                    status.Text="已就绪。预览窗口按任意键关闭，标定按 S 保存、Esc 退出。";
                    SetBusy(false);
                }
            } catch(Exception e) { if(!IsDisposed) status.Text="启动失败  "+e.Message; }
        };
        FormClosing+=delegate(object sender,FormClosingEventArgs ev) {
            if(runningLive) { ev.Cancel=true; MessageBox.Show(this,"实际操作仍在运行，请先按 F12 停止。"); }
        };
    }

    private void SetBusy(bool value) {
        busy=value;
        foreach(Control c in actions) c.Enabled=!value;
    }

    private void Open(string dir) {
        string path=Path.Combine(Bundle.Root,dir);
        Directory.CreateDirectory(path);
        Process.Start(new ProcessStartInfo(path){ UseShellExecute=true });
    }

    private void StartChoice() {
        int i=mode.SelectedIndex;
        string[] args = {"", " --live", " --live --allow-buy", " --live --burst", " --live --burst --clock-warp",
                         " --live --loop", " --live --loop --clock-warp"};
        if(i!=0 && MessageBox.Show(this, extra.Text + "\n\n请核对所选商品、价格和余额。是否继续？",
               mode.Text, MessageBoxButtons.YesNo,MessageBoxIcon.Warning,MessageBoxDefaultButton.Button2)!=DialogResult.Yes) return;
        Run("snipe-flow --launcher-mode"+args[i],i!=0);
    }

    private async void Run(string command,bool live) {
        if(busy) return;
        SetBusy(true); runningLive=live;
        try {
            var info=Bundle.Command(command);
            if(live) { info.UseShellExecute=true; info.Verb="runas"; }
            status.Text="运行中。请让游戏保持前台，按 F12 可停止识别任务。";
            using(var process=Process.Start(info)) {
                await Task.Run((Action)process.WaitForExit);
                if(IsDisposed) return;
                int code=process.ExitCode;
                status.Text=code==0?(command.Contains("--rehearse")?"离线演练通过，未发送点击或修改时间。":"操作已结束。可在日志和运行记录中查看详情。"):
                    code==3?"未等到按钮或弹窗，已停止。请检查预览框和倒计时。":
                    code==4?"操作已停止。":code==5?"游戏失去前台或窗口发生变化，请重新预览。":
                    code==7?"检测到余额不足，已停止。":"运行结束，退出码 "+code+"。请确认游戏已打开，并查看日志。";
            }
        } catch(Exception ex) { if(!IsDisposed) status.Text="未能启动  "+ex.Message; }
        finally { runningLive=false; if(!IsDisposed) SetBusy(false); }
    }
}

internal static class Program {
    [DllImport("user32.dll")] static extern bool SetProcessDPIAware();
    [STAThread] static int Main(string[] args) {
        SetProcessDPIAware();
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        try {
            if(args.Length==1 && args[0]=="--self-test") return Bundle.Verify();
            Application.Run(new Home());
            return 0;
        } catch(Exception e) {
            if (args.Length==0) MessageBox.Show(e.Message,"启动失败",MessageBoxButtons.OK,MessageBoxIcon.Error);
            else File.WriteAllText(Path.Combine(Path.GetTempPath(),"AuctionAdaptive-self-test-error.txt"),e.ToString());
            return 1;
        }
    }
}
