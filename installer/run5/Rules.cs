using System;
using System.Collections;
using System.Collections.Generic;
using System.Drawing;
using System.IO;
using System.Text;
using System.Text.RegularExpressions;
using System.Web.Script.Serialization;
using System.Windows.Forms;

// 個人回覆規則：存在 app\core\reply-rules.json（每個人自己的電腦，更新時保留）。
// 秘書建議（app\core\rule-learning.json 的 suggest）由背景監控寫入，這裡只讀；同意或拒絕都寫進 reply-rules.json。
internal static class Rules
{
	private static Form open;

	public static string RulesPath(string root) { return Path.Combine(root, "app\\core\\reply-rules.json"); }

	public static string LearnPath(string root) { return Path.Combine(root, "app\\core\\rule-learning.json"); }

	public static Dictionary<string, object> Load(string path)
	{
		try
		{
			if (File.Exists(path))
			{
				Dictionary<string, object> d = new JavaScriptSerializer().Deserialize<Dictionary<string, object>>(File.ReadAllText(path, Encoding.UTF8));
				if (d != null) return d;
			}
		}
		catch { }
		return new Dictionary<string, object>();
	}

	public static List<string> List(Dictionary<string, object> d, string key)
	{
		List<string> list = new List<string>();
		object v;
		if (d.TryGetValue(key, out v) && v is IEnumerable && !(v is string))
		{
			foreach (object o in (IEnumerable)v)
			{
				string s = Convert.ToString(o).Trim();
				if (s.Length > 0) list.Add(s);
			}
		}
		return list;
	}

	private static bool Flag(Dictionary<string, object> d, string key, bool def)
	{
		object v;
		if (d.TryGetValue(key, out v) && v is bool) return (bool)v;
		return def;
	}

	public static void Save(string root, Dictionary<string, object> d)
	{
		string path = RulesPath(root);
		string tmp = path + ".tmp";
		File.WriteAllText(tmp, new JavaScriptSerializer().Serialize(d), new UTF8Encoding(false));
		if (File.Exists(path)) File.Replace(tmp, path, null);
		else File.Move(tmp, path);
	}

	// 背景監控建議「之後不擬」、使用者還沒回答過的寄件人
	public static List<KeyValuePair<string, int>> Suggestions(string root)
	{
		List<KeyValuePair<string, int>> list = new List<KeyValuePair<string, int>>();
		Dictionary<string, object> rules = Load(RulesPath(root));
		if (!Flag(rules, "learn", true)) return list;
		List<string> answered = List(rules, "never");
		answered.AddRange(List(rules, "always"));
		answered.AddRange(List(rules, "dismissed"));
		object v;
		Dictionary<string, object> learn = Load(LearnPath(root));
		if (learn.TryGetValue("suggest", out v) && v is IEnumerable)
		{
			foreach (object o in (IEnumerable)v)
			{
				Dictionary<string, object> item = o as Dictionary<string, object>;
				if (item == null || !item.ContainsKey("address")) continue;
				string addr = Convert.ToString(item["address"]).Trim().ToLowerInvariant();
				if (addr.Length == 0 || answered.Exists(a => string.Equals(a, addr, StringComparison.OrdinalIgnoreCase))) continue;
				int n = 0;
				if (item.ContainsKey("count")) int.TryParse(Convert.ToString(item["count"]), out n);
				list.Add(new KeyValuePair<string, int>(addr, n));
			}
		}
		return list;
	}

	private static void Answer(string root, string addr, bool skip)
	{
		Dictionary<string, object> rules = Load(RulesPath(root));
		string key = skip ? "never" : "dismissed";
		List<string> list = List(rules, key);
		if (!list.Contains(addr)) list.Add(addr);
		rules[key] = list.ToArray();
		Save(root, rules);
	}

	private static string[] Lines(TextBox t)
	{
		List<string> list = new List<string>();
		foreach (string raw in t.Text.Split(new char[] { '\r', '\n', ',', ';', '；', '，' }, StringSplitOptions.RemoveEmptyEntries))
		{
			string s = raw.Trim();
			if (s.Length > 0 && !list.Contains(s)) list.Add(s);
		}
		return list.ToArray();
	}

	private static bool LooksLikeSender(string s)
	{
		return Regex.IsMatch(s, "^([^@\\s]+@)?@?[A-Za-z0-9-]+(\\.[A-Za-z0-9-]+)+$");
	}

	private static TextBox Box(Form f, string label, int y, IEnumerable<string> lines)
	{
		Label l = new Label();
		l.Text = label;
		l.Left = 24; l.Top = y; l.Width = 470; l.Height = 22;
		f.Controls.Add(l);
		TextBox t = new TextBox();
		t.Multiline = true;
		t.ScrollBars = ScrollBars.Vertical;
		t.Left = 26; t.Top = y + 24; t.Width = 452; t.Height = 64;
		t.Text = string.Join("\r\n", new List<string>(lines).ToArray());
		f.Controls.Add(t);
		return t;
	}

	public static void Show(string root)
	{
		if (open != null && !open.IsDisposed)
		{
			open.Activate();
			return;
		}
		Form f = Build(root);
		open = f;
		f.FormClosed += (a, b) => { if (open == f) open = null; };
		f.Show();
		f.Activate();
	}

	// 只建立畫面不顯示（Show 用；測試時也用它在背景畫出來）
	internal static Form Build(string root)
	{
		Dictionary<string, object> rules = Load(RulesPath(root));
		Form f = new Form();
		List<KeyValuePair<string, int>> pending = Suggestions(root);
		int top = 0;
		Desk.Style(f, "Outlook AI 秘書 回覆規則", 600 + (pending.Count > 0 ? 96 : 0));
		try { f.Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath); } catch { }
		Desk.Text(f, "回覆規則", 14, 34, true);
		Desk.Text(f, "決定哪些信要讓秘書擬回覆草稿。這裡的設定優先，沒設定的照預設判斷。從下一封新信開始套用。", 50, 44, false);
		top = 96;
		if (pending.Count > 0)
		{
			KeyValuePair<string, int> s = pending[0];
			Label q = Desk.Text(f, "秘書建議：你最近刪掉了 " + s.Value + " 封「" + s.Key + "」的回覆草稿沒有寄出，之後這個寄件人的信都不擬回覆？", top, 44, false);
			q.ForeColor = Color.FromArgb(138, 75, 0);
			Button yes = Desk.Btn(f, "好，之後不擬", 24, top + 48, 140);
			Button no = Desk.Btn(f, "不用，繼續擬", 172, top + 48, 140);
			no.BackColor = Color.FromArgb(120, 130, 140);
			string addr = s.Key;
			yes.Click += (a, b) => { try { Answer(root, addr, true); } catch { } f.Close(); Show(root); };
			no.Click += (a, b) => { try { Answer(root, addr, false); } catch { } f.Close(); Show(root); };
			top += 96;
		}
		TextBox always = Box(f, "一定要擬回覆的寄件人（一行一個，可寫信箱或 @網域）", top, List(rules, "always"));
		TextBox never = Box(f, "一律不擬回覆的寄件人", top + 96, List(rules, "never"));
		TextBox subj = Box(f, "主旨含這些字就不擬回覆（一行一個，例如：週報、系統通知）", top + 192, List(rules, "neverSubject"));
		int y = top + 290;
		CheckBox skipIn = Desk.Choice(f, "不擬內部同事來信的回覆", y, Flag(rules, "skipInternal", false));
		CheckBox skipOut = Desk.Choice(f, "不擬外部來信的回覆", y + 30, Flag(rules, "skipExternal", false));
		CheckBox skipFw = Desk.Choice(f, "不擬「轉發給工程／生管／品保」的草稿", y + 60, Flag(rules, "skipForward", false));
		CheckBox learn = Desk.Choice(f, "我常刪掉同一個寄件人的草稿時，問我之後要不要略過", y + 90, Flag(rules, "learn", true));
		Label err = Desk.Text(f, "", y + 124, 24, false);
		err.ForeColor = Color.FromArgb(170, 40, 40);
		Button save = Desk.Btn(f, "儲存", 230, y + 150, 120);
		Button cancel = Desk.Btn(f, "取消", 358, y + 150, 120);
		cancel.BackColor = Color.FromArgb(120, 130, 140);
		cancel.Click += (a, b) => f.Close();
		save.Click += (a, b) =>
		{
			string[] al = Lines(always), nv = Lines(never);
			foreach (string s in al) if (!LooksLikeSender(s)) { err.Text = "「" + s + "」看起來不是信箱或網域。"; return; }
			foreach (string s in nv) if (!LooksLikeSender(s)) { err.Text = "「" + s + "」看起來不是信箱或網域。"; return; }
			foreach (string s in al)
			{
				if (Array.Exists(nv, x => string.Equals(x, s, StringComparison.OrdinalIgnoreCase))) { err.Text = "「" + s + "」同時在「一定要擬」和「一律不擬」，請留一邊。"; return; }
			}
			Dictionary<string, object> d = Load(RulesPath(root));
			d["version"] = 1;
			d["always"] = al;
			d["never"] = nv;
			d["neverSubject"] = Lines(subj);
			d["skipInternal"] = skipIn.Checked;
			d["skipExternal"] = skipOut.Checked;
			d["skipForward"] = skipFw.Checked;
			d["learn"] = learn.Checked;
			try
			{
				Save(root, d);
				f.Close();
			}
			catch (Exception ex)
			{
				err.Text = "沒有存成功：" + ex.Message;
			}
		};
		f.Shown += (a, b) => { f.ActiveControl = save; };
		return f;
	}
}
