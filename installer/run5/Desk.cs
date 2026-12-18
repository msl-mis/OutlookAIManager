using System;
using System.Drawing;
using System.IO;
using System.Windows.Forms;
using Microsoft.Win32;

internal static class Desk
{
	public const string Changes = "新增\u3000案件追蹤、追問與回覆草稿、提醒及早報（選用）。\n移除\u3000監控畫面的階段代碼、工程摘要的圖元編號及量測雜訊。\n保留\u3000人工寄出、附件核對及原有設定。";

	public static string Root = AppDomain.CurrentDomain.BaseDirectory;

	public static string Key = "Software\\Microsoft\\Windows\\CurrentVersion\\Run";

	public static string Name = "OutlookAIManager.Run5";

	public static string Command(string file)
	{
		return "\"" + file + "\" /login";
	}

	public static bool Auto(string exe, bool? value)
	{
		using (RegistryKey registryKey = Registry.CurrentUser.CreateSubKey(Key))
		{
		string text = registryKey.GetValue(Name) as string;
		bool flag = string.Equals(text, Command(exe), StringComparison.OrdinalIgnoreCase);
		bool? flag2 = value;
		if (flag2 == true && flag2.HasValue && !flag)
		{
			if (text != null)
			{
				throw new Exception("已有另一個安裝位置的登入啟動設定。請先在原版取消勾選。");
			}
			registryKey.SetValue(Name, Command(exe));
			return true;
		}
		bool? flag3 = value;
		if (flag3 != true && flag3.HasValue && flag)
		{
			registryKey.DeleteValue(Name, throwOnMissingValue: false);
			return false;
		}
		return flag;
		}
	}

	public static void Link(string dir, string exe)
	{
		Type typeFromProgID = Type.GetTypeFromProgID("WScript.Shell", throwOnError: true);
		dynamic val = Activator.CreateInstance(typeFromProgID);
		string text = Path.Combine(dir, "Outlook AI 秘書.lnk");
		if (!File.Exists(text))
		{
			dynamic val2 = val.CreateShortcut(text);
			val2.TargetPath = exe;
			val2.WorkingDirectory = Path.GetDirectoryName(exe);
			string ico = Path.Combine(Path.GetDirectoryName(exe), "assets\\icons\\secretary.ico");
			if (File.Exists(ico)) val2.IconLocation = ico;
			val2.Save();
		}
	}

	public static void Style(Form f, string title, int height)
	{
		f.Text = title;
		f.Font = new Font("Microsoft JhengHei UI", 10f);
		f.AutoScaleMode = AutoScaleMode.Dpi;
		f.ClientSize = new Size(500, height);
		f.StartPosition = FormStartPosition.CenterScreen;
		f.FormBorderStyle = FormBorderStyle.FixedSingle;
		f.MaximizeBox = false;
		f.BackColor = Color.White;
		f.ForeColor = Color.FromArgb(18, 52, 72);
	}

	public static Label Text(Form f, string s, int y, int h, bool big)
	{
		Label label = new Label();
		label.Text = s;
		label.Left = 24;
		label.Top = y;
		label.Width = 454;
		label.Height = h;
		label.AutoEllipsis = true;
		Label label2 = label;
		if (big)
		{
			label2.Font = new Font(f.Font.FontFamily, 15f, FontStyle.Bold);
		}
		f.Controls.Add(label2);
		return label2;
	}

	public static CheckBox Choice(Form f, string s, int y, bool val)
	{
		CheckBox checkBox = new CheckBox();
		checkBox.Text = s;
		checkBox.Checked = val;
		checkBox.Left = 25;
		checkBox.Top = y;
		checkBox.Width = 455;
		checkBox.Height = 30;
		CheckBox checkBox2 = checkBox;
		f.Controls.Add(checkBox2);
		return checkBox2;
	}

	public static Button Btn(Form f, string s, int x, int y, int w)
	{
		Button button = new Button();
		button.Left = x;
		button.Top = y;
		button.Width = w;
		button.Height = 39;
		button.Text = s;
		button.FlatStyle = FlatStyle.Flat;
		button.BackColor = Color.FromArgb(17, 91, 111);
		button.ForeColor = Color.White;
		Button button2 = button;
		button2.FlatAppearance.BorderSize = 0;
		f.Controls.Add(button2);
		return button2;
	}
}
