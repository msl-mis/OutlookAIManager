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

	// 只有公用尾碼、不能當成一家公司的網域
	private static readonly string[] Suffixes = { "com", "net", "org", "edu", "gov", "biz", "info", "io", "co", "tw", "cn", "hk", "jp", "kr", "sg", "my", "vn", "th", "us", "uk", "de", "fr", "eu",
		"com.tw", "net.tw", "org.tw", "edu.tw", "gov.tw", "idv.tw", "com.cn", "net.cn", "org.cn", "com.hk", "co.jp", "ne.jp", "or.jp", "co.kr", "com.sg", "com.my", "com.vn", "co.th", "co.uk", "org.uk", "com.au" };

	public static string RulesPath(string root) { return Path.Combine(root, "app\\core\\reply-rules.json"); }

	public static string LearnPath(string root) { return Path.Combine(root, "app\\core\\rule-learning.json"); }

	// broken：檔案在但讀不出來
	public static Dictionary<string, object> Load(string path, out bool broken)
	{
		broken = false;
		try
		{
			if (File.Exists(path))
			{
				Dictionary<string, object> d = new JavaScriptSerializer().Deserialize<Dictionary<string, object>>(File.ReadAllText(path, Encoding.UTF8));
				if (d != null) return d;
				broken = true;
			}
		}
		catch { broken = true; }
		return new Dictionary<string, object>();
	}

	public static Dictionary<string, object> Load(string path)
	{
		bool broken;
		return Load(path, out broken);
	}

	public static bool Broken(string root)
	{
		bool broken;
		Load(RulesPath(root), out broken);
		return broken;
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

	// 「草稿常被刪掉時問我」沒設定過時，跟安裝時的「寄件學習」選擇一樣
	private static bool LearnDefault(string root)
	{
		Dictionary<string, object> s = Load(Path.Combine(root, "app\\core\\settings.json"));
		return Flag(s, "learning", true);
	}

	public static void Save(string root, Dictionary<string, object> d)
	{
		string path = RulesPath(root);
		bool broken;
		Load(path, out broken);
		if (broken) { try { File.Copy(path, path + ".bad", true); } catch { } }
		string tmp = path + ".tmp";
		File.WriteAllText(tmp, new JavaScriptSerializer().Serialize(d), new UTF8Encoding(false));
		if (File.Exists(path)) File.Replace(tmp, path, null);
		else File.Move(tmp, path);
	}

	public static string Norm(string s)
	{
		return (s ?? "").Normalize(NormalizationForm.FormKC).Trim().ToLowerInvariant();
	}

	// 背景監控建議「之後不擬」、使用者還沒回答過的寄件人
	public static List<KeyValuePair<string, int>> Suggestions(string root)
	{
		List<KeyValuePair<string, int>> list = new List<KeyValuePair<string, int>>();
		Dictionary<string, object> rules = Load(RulesPath(root));
		if (!Flag(rules, "learn", LearnDefault(root))) return list;
		List<string> answered = new List<string>();
		foreach (string k in new string[] { "never", "always", "dismissed" }) foreach (string s in List(rules, k)) answered.Add(Norm(s));
		object v;
		Dictionary<string, object> learn = Load(LearnPath(root));
		if (learn.TryGetValue("suggest", out v) && v is IEnumerable)
		{
			foreach (object o in (IEnumerable)v)
			{
				Dictionary<string, object> item = o as Dictionary<string, object>;
				if (item == null || !item.ContainsKey("address")) continue;
				string addr = Norm(Convert.ToString(item["address"]));
				if (addr.Length == 0 || answered.Contains(addr)) continue;
				int n = 0;
				if (item.ContainsKey("count")) int.TryParse(Convert.ToString(item["count"]), out n);
				list.Add(new KeyValuePair<string, int>(addr, n));
			}
		}
		return list;
	}

	private static string[] Lines(TextBox t)
	{
		List<string> list = new List<string>();
		foreach (string raw in t.Text.Split(new char[] { '\r', '\n', ',', ';', '；', '，', '、' }, StringSplitOptions.RemoveEmptyEntries))
		{
			string s = Norm(raw);
			if (s.Length > 0 && !list.Contains(s)) list.Add(s);
		}
		return list.ToArray();
	}

	// 信箱或網域：統一寫法（cust.com → @cust.com）；不合格回傳錯誤訊息
	private static string Sender(string s, bool domainOnly, out string fixedValue)
	{
		fixedValue = s;
		string domain;
		if (s.Contains("@") && !s.StartsWith("@"))
		{
			if (domainOnly) return "「" + s + "」請只寫網域（例如 @group.com.tw）。";
			if (!Regex.IsMatch(s, "^[^@\\s]+@[a-z0-9-]+(\\.[a-z0-9-]+)+$")) return "「" + s + "」看起來不是信箱。";
			return null;
		}
		domain = s.TrimStart('@');
		if (!Regex.IsMatch(domain, "^[a-z0-9-]+(\\.[a-z0-9-]+)+$") && !Regex.IsMatch(domain, "^[a-z0-9-]+$")) return "「" + s + "」看起來不是信箱或網域。";
		if (Array.IndexOf(Suffixes, domain) >= 0 || !domain.Contains(".")) return "「" + s + "」範圍太大（會包含所有公司），請寫完整的公司網域，例如 @customer.com.tw。";
		fixedValue = "@" + domain;
		return null;
	}

	private static string Senders(string[] input, bool domainOnly, List<string> output)
	{
		foreach (string s in input)
		{
			string v;
			string err = Sender(s, domainOnly, out v);
			if (err != null) return err;
			if (!output.Contains(v)) output.Add(v);
		}
		return null;
	}

	private static string Keyword(string w)
	{
		bool ascii = Regex.IsMatch(w, "^[\\x00-\\x7f]+$");
		if (ascii && w.Replace(" ", "").Length < 3) return "主旨關鍵字「" + w + "」太短，英文請至少 3 個字母（例如 weekly），避免擋到不相關的信。";
		if (!ascii && w.Length < 2) return "主旨關鍵字「" + w + "」太短，請至少 2 個字。";
		return null;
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
		t.Left = 26; t.Top = y + 24; t.Width = 452; t.Height = 56;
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
		bool broken;
		Dictionary<string, object> rules = Load(RulesPath(root), out broken);
		Form f = new Form();
		List<KeyValuePair<string, int>> pending = Suggestions(root);
		int extra = (pending.Count > 0 ? 96 : 0) + (broken ? 30 : 0);
		Desk.Style(f, "Outlook AI 秘書 回覆規則", 690 + extra);
		try { f.Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath); } catch { }
		Desk.Text(f, "回覆規則", 14, 34, true);
		Desk.Text(f, "決定哪些信要讓秘書擬回覆草稿，沒設定的照預設判斷。只影響這台電腦，從下一封新信開始套用。", 50, 44, false);
		int top = 96;
		if (broken)
		{
			Label bad = Desk.Text(f, "原本的規則檔讀不到（可能損壞），目前照預設判斷。重新設定後按儲存即可。", top, 26, false);
			bad.ForeColor = Color.FromArgb(170, 40, 40);
			top += 30;
		}
		Button yes = null, no = null;
		string suggested = null;
		if (pending.Count > 0)
		{
			KeyValuePair<string, int> s = pending[0];
			suggested = s.Key;
			Label q = Desk.Text(f, "秘書建議：最近 30 天你刪掉了 " + s.Value + " 封「" + s.Key + "」的 AI 回覆草稿，也沒有自己另外回覆。之後這個寄件人的信都不擬回覆？", top, 44, false);
			q.ForeColor = Color.FromArgb(138, 75, 0);
			yes = Desk.Btn(f, "好，之後不擬", 24, top + 48, 140);
			no = Desk.Btn(f, "不用，繼續擬", 172, top + 48, 140);
			no.BackColor = Color.FromArgb(120, 130, 140);
			top += 96;
		}
		TextBox always = Box(f, "一定要擬回覆的寄件人（一行一個，信箱或 @網域；優先於下面所有條件）", top, List(rules, "always"));
		TextBox never = Box(f, "一律不擬回覆的寄件人（寫得越具體的優先，例如信箱優先於 @網域）", top + 86, List(rules, "never"));
		TextBox subj = Box(f, "主旨含這些字就不擬（一行一個，例如：週報、系統通知、weekly）", top + 172, List(rules, "neverSubject"));
		TextBox inner = Box(f, "也算內部同事的網域（集團、子公司，例如 @group.com.tw）", top + 258, List(rules, "internalDomains"));
		int y = top + 346;
		CheckBox skipIn = Desk.Choice(f, "不擬內部同事來信的回覆", y, Flag(rules, "skipInternal", false));
		CheckBox skipOut = Desk.Choice(f, "不擬外部來信的回覆", y + 28, Flag(rules, "skipExternal", false));
		CheckBox skipFw = Desk.Choice(f, "不擬「轉發給工程／生管／品保」的草稿（含詢價轉工程）", y + 56, Flag(rules, "skipForward", false));
		CheckBox learn = Desk.Choice(f, "常刪掉同一個寄件人的草稿時，問我之後要不要略過", y + 84, Flag(rules, "learn", LearnDefault(root)));
		Label err = Desk.Text(f, "", y + 116, 44, false);
		err.ForeColor = Color.FromArgb(170, 40, 40);
		Button save = Desk.Btn(f, "儲存", 230, y + 164, 120);
		Button cancel = Desk.Btn(f, "取消", 358, y + 164, 120);
		cancel.BackColor = Color.FromArgb(120, 130, 140);
		cancel.Click += (a, b) => f.Close();

		// 讀畫面上的設定並檢查；有問題回傳 null 並顯示原因
		Func<Dictionary<string, object>> collect = () =>
		{
			List<string> al = new List<string>(), nv = new List<string>(), dom = new List<string>(), words = new List<string>();
			string e = Senders(Lines(always), false, al) ?? Senders(Lines(never), false, nv) ?? Senders(Lines(inner), true, dom);
			if (e == null)
			{
				foreach (string w in Lines(subj)) { e = Keyword(w); if (e != null) break; words.Add(w); }
			}
			if (e == null)
			{
				foreach (string s in al) if (nv.Contains(s)) { e = "「" + s + "」同時在「一定要擬」和「一律不擬」，請留一邊。"; break; }
			}
			if (e == null && skipIn.Checked && skipOut.Checked && al.Count == 0) e = "內部和外部都不擬，就不會有任何回覆草稿。若只想擬特定寄件人，請填在「一定要擬回覆的寄件人」。";
			if (e != null) { err.Text = e; return null; }
			Dictionary<string, object> d = Load(RulesPath(root));
			d["version"] = 2;
			d["always"] = al.ToArray();
			d["never"] = nv.ToArray();
			d["neverSubject"] = words.ToArray();
			d["internalDomains"] = dom.ToArray();
			d["skipInternal"] = skipIn.Checked;
			d["skipExternal"] = skipOut.Checked;
			d["skipForward"] = skipFw.Checked;
			d["learn"] = learn.Checked;
			return d;
		};
		Func<Dictionary<string, object>, bool> store = (d) =>
		{
			try { Save(root, d); return true; }
			catch (Exception ex) { err.Text = "沒有存成功：" + ex.Message; return false; }
		};
		save.Click += (a, b) =>
		{
			Dictionary<string, object> d = collect();
			if (d != null && store(d)) f.Close();
		};
		if (yes != null)
		{
			// 回答建議時，畫面上改到一半的設定也一起存，不會不見
			EventHandler answer = (a, b) =>
			{
				Dictionary<string, object> d = collect();
				if (d == null) return;
				bool skip = a == yes;
				string key = skip ? "never" : "dismissed";
				List<string> list = List(d, key);
				string v = skip ? suggested : Norm(suggested);
				if (!list.Contains(v)) list.Add(v);
				d[key] = list.ToArray();
				if (!store(d)) return;
				f.Close();
				Show(root);
			};
			yes.Click += answer;
			no.Click += answer;
		}
		f.Shown += (a, b) => { f.ActiveControl = save; };
		return f;
	}
}
