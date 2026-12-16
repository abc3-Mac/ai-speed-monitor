// Desktop panel for the local AI speed monitor: a small borderless window that sits on the desktop (under
// ordinary windows, on every Space) and shows each machine's speed, tokens and what they would have cost at
// Claude list prices, for today, this week, this month and all time. Reads the monitor's JSON every 3 seconds.
// Drag it anywhere; its place is remembered. Right-click for settings, a PNG snapshot, and Quit. Build: ./build.sh
// Another monitor address:  defaults write io.github.abc3-mac.aipanel monitorURL http://host:8099
import SwiftUI
import AppKit

struct Host: Decodable, Identifiable {
    let name: String; let model: String
    let in_tok: Double; let out_tok: Double; let cached_tok: Double?
    let last_write: Double; let avg_write: Double; let live_write: Double
    let phase: String; let seen_ago: Double?; let recent_n: Int; let recent_out: Double
    let periods: [String: [Double]]?; let mem: Mem?; let hot: Double?
    var id: String { name }
}
struct Mem: Decodable {
    let size: Double?; let vram: Double?; let gpu_temp: Double?
    /// "22% graphics · 61 °C"; empty when the server reports nothing.
    var text: String {
        var a: [String] = []
        if let s = size, s > 0 { a.append(String(format: "%.0f%% graphics", (vram ?? 0) / s * 100)) }
        if let t = gpu_temp { a.append(String(format: "%.0f °C", t)) }
        return a.isEmpty ? "" : " · " + a.joined(separator: " · ")
    }
}
struct Price: Decodable { let name: String; let `in`: Double; let out: Double; let cached: Double? }
struct Prices: Decodable { let models: [Price] }
struct StateDoc: Decodable { let hosts: [Host]; let prices: Prices }

@MainActor final class Model: ObservableObject {
    @Published var doc: StateDoc?; @Published var ok = false
    func start() {
        Timer.scheduledTimer(withTimeInterval: 3, repeats: true) { _ in Task { @MainActor in await self.load() } }
        Task { await load() }
    }
    func load() async {
        guard let u = URL(string: monitorURL() + "/api/state") else { return }
        var r = URLRequest(url: u); r.timeoutInterval = 6
        if let (d, _) = try? await URLSession.shared.data(for: r), let s = try? JSONDecoder().decode(StateDoc.self, from: d) { doc = s; ok = true } else { ok = false }
    }
}

func monitorURL() -> String { UserDefaults.standard.string(forKey: "monitorURL") ?? "http://127.0.0.1:8099" }

func short(_ n: Double) -> String {
    n >= 1e6 ? String(format: "%.1fM", n / 1e6) : n >= 1e3 ? String(format: "%.0fk", n / 1e3) : String(format: "%.0f", n)
}
func idle(_ s: Double) -> String { s < 3600 ? String(format: "idle %.0f min", s / 60) : String(format: "idle %.1f h", s / 3600) }

let PERIODS: [(key: String, name: String)] = [("day", "Today"), ("week", "This week"), ("month", "This month"), ("all", "All time")]
/// Tokens [read, written, re-used] of one machine in a period.
func toks(_ h: Host, _ key: String) -> [Double] {
    let t = key == "all" ? [h.in_tok, h.out_tok, h.cached_tok ?? 0] : (h.periods?[key] ?? [])
    return t + Array(repeating: 0, count: max(0, 3 - t.count))
}
func cost(_ t: [Double], _ p: Price) -> Double { t[0] / 1e6 * p.in + t[1] / 1e6 * p.out + t[2] / 1e6 * (p.cached ?? p.in) }
func money(_ v: Double) -> String { v >= 100 ? String(format: "$%.0f", v) : String(format: "$%.2f", v) }
func tier(_ p: Price) -> String { p.name.replacingOccurrences(of: "Claude ", with: "").components(separatedBy: " ").first ?? p.name }
let LABEL: CGFloat = 60, TOK: CGFloat = 48

/// One line: label, tokens, then dollars with one column per Claude model.
struct Line: View {
    let label: String; let t: [Double]; let prices: [Price]; var bold = false
    var body: some View {
        HStack(spacing: 0) {
            Text(label).font(.system(size: 10, weight: bold ? .semibold : .regular)).foregroundStyle(.secondary).frame(width: LABEL, alignment: .leading)
            Text(short(t[0] + t[1] + t[2])).font(.system(size: 11)).monospacedDigit().foregroundStyle(.secondary).frame(width: TOK, alignment: .trailing)
            ForEach(prices, id: \.name) { p in
                Text(money(cost(t, p))).font(.system(size: 11, weight: bold ? .semibold : .regular)).monospacedDigit().frame(maxWidth: .infinity, alignment: .trailing)
            }
        }
    }
}

struct Row: View {
    let h: Host; let prices: [Price]
    @AppStorage("showTokens") var showTokens = true
    @AppStorage("showCosts") var showCosts = true
    @AppStorage("machinePeriod") var machinePeriod = "all"
    @AppStorage("showModel") var showModel = true
    var busy: Bool { (h.seen_ago ?? 1e9) < 60 && (h.phase != "idle" || h.recent_n > 0) }
    var speed: Double { h.live_write > 0 ? h.live_write : h.last_write }
    var body: some View {
        let t = toks(h, machinePeriod)
        VStack(alignment: .leading, spacing: 3) {
            HStack(spacing: 6) {
                Circle().fill(busy ? Color.green : Color.gray.opacity(0.6)).frame(width: 8, height: 8)
                Text(h.name).font(.system(size: 14, weight: .semibold))
                Spacer()
                if busy { Text(String(format: "%.0f", speed)).font(.system(size: 18, weight: .bold, design: .rounded)).monospacedDigit()
                          Text("tok/s").font(.system(size: 10)).foregroundStyle(.secondary) }
                else { Text(idle(h.seen_ago ?? 0)).font(.system(size: 11)).foregroundStyle(.secondary) }
            }
            if showModel { Text(h.model + (h.mem?.text ?? "")).font(.system(size: 10)).foregroundStyle((h.mem?.gpu_temp ?? 0) >= (h.hot ?? 80) ? Color.red : Color.secondary).lineLimit(1).minimumScaleFactor(0.8) }
            if showTokens { Text("read \(short(t[0]))\(t[2] > 0 ? " · re-used \(short(t[2]))" : "") · wrote \(short(t[1]))").font(.system(size: 10)).foregroundStyle(.secondary) }
            if showCosts { Line(label: PERIODS.first { $0.key == machinePeriod }?.name ?? "", t: t, prices: prices) }
        }
    }
}

struct Panel: View {
    @ObservedObject var m: Model
    @AppStorage("showTokens") var showTokens = true
    @AppStorage("showCosts") var showCosts = true
    @AppStorage("floatOnTop") var floatOnTop = false
    @AppStorage("solid") var solid = true
    @AppStorage("showModel") var showModel = true
    @AppStorage("machinePeriod") var machinePeriod = "all"
    var body: some View {
        let prices = showCosts ? (m.doc?.prices.models ?? []) : []
        VStack(alignment: .leading, spacing: 9) {
            HStack(spacing: 0) {
                Text("Local AI").font(.system(size: 11, weight: .semibold)).foregroundStyle(.secondary).frame(width: LABEL, alignment: .leading)
                if m.ok { Text("tokens").font(.system(size: 10, weight: .medium)).foregroundStyle(.secondary).frame(width: TOK, alignment: .trailing)
                          ForEach(prices, id: \.name) { p in Text(tier(p)).font(.system(size: 10, weight: .medium)).foregroundStyle(.secondary).frame(maxWidth: .infinity, alignment: .trailing) }
                          if prices.isEmpty { Spacer() } }
                else { Spacer(); Text("no data").font(.system(size: 10)).foregroundStyle(.orange) }
            }
            if let d = m.doc {
                ForEach(d.hosts) { h in Row(h: h, prices: m.doc?.prices.models ?? []); Divider().opacity(0.4) }
                Text(d.hosts.count == 1 ? "Totals" : "All \(d.hosts.count) machines").font(.system(size: 11, weight: .semibold))
                VStack(spacing: 4) {
                    ForEach(PERIODS, id: \.key) { p in
                        Line(label: p.name, t: d.hosts.reduce([0.0, 0.0, 0.0]) { a, h in let t = toks(h, p.key); return [a[0] + t[0], a[1] + t[1], a[2] + t[2]] }, prices: prices, bold: p.key == "all")
                    }
                }
            } else { Text("waiting for the monitor…").font(.system(size: 11)).foregroundStyle(.secondary) }
        }
        .padding(12).frame(width: 300)
        .background(Color(red: 0.11, green: 0.12, blue: 0.15).opacity(solid ? 0.95 : 0.55), in: RoundedRectangle(cornerRadius: 16, style: .continuous))
        .environment(\.colorScheme, .dark)
        .contextMenu { Picker("Each machine shows", selection: $machinePeriod) { ForEach(PERIODS, id: \.key) { Text($0.name).tag($0.key) } }
                       Toggle("Float above windows", isOn: $floatOnTop)
                       Toggle("Show model and hardware", isOn: $showModel)
                       Toggle("Show dollar figures", isOn: $showCosts)
                       Toggle("Show token counts", isOn: $showTokens)
                       Toggle("Solid background", isOn: $solid)
                       Divider()
                       Button("Save PNG snapshot") { NotificationCenter.default.post(name: .init("AIPanelSnapshot"), object: nil) }
                       Button("Open full monitor") { if let u = URL(string: monitorURL()) { NSWorkspace.shared.open(u) } }
                       Button("Quit panel") { NSApp.terminate(nil) } }
    }
}

/// SwiftUI content swallows the click, so the window never saw the drag: start the move here.
final class DragHost<V: View>: NSHostingView<V> {
    override func mouseDown(with e: NSEvent) { window?.performDrag(with: e) }
    override func acceptsFirstMouse(for e: NSEvent?) -> Bool { true }
}

@MainActor final class AppDelegate: NSObject, NSApplicationDelegate {
    var win: NSWindow!; let model = Model()
    func applyLevel() {
        let top = UserDefaults.standard.bool(forKey: "floatOnTop")
        let lvl: NSWindow.Level = top ? .floating : NSWindow.Level(rawValue: Int(CGWindowLevelForKey(.desktopIconWindow)) + 1)
        if win.level != lvl { win.level = lvl; win.orderFrontRegardless() }
    }
    /// Writes the panel as it looks now to ~/Pictures/AI Panel/ and shows the file in the Finder.
    func snapshot() {
        guard let v = win.contentView, let rep = v.bitmapImageRepForCachingDisplay(in: v.bounds) else { return }
        v.cacheDisplay(in: v.bounds, to: rep)
        guard let png = rep.representation(using: .png, properties: [:]) else { return }
        let dir = FileManager.default.urls(for: .picturesDirectory, in: .userDomainMask)[0].appendingPathComponent("AI Panel")
        try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        let f = DateFormatter(); f.dateFormat = "yyyy-MM-dd 'at' HH.mm.ss"
        let url = dir.appendingPathComponent("AI Panel \(f.string(from: Date())).png")
        if (try? png.write(to: url)) != nil { NSWorkspace.shared.activateFileViewerSelecting([url]) }
    }
    func applicationDidFinishLaunching(_ n: Notification) {
        NotificationCenter.default.addObserver(forName: .init("AIPanelSnapshot"), object: nil, queue: .main) { [weak self] _ in Task { @MainActor in self?.snapshot() } }
        DistributedNotificationCenter.default().addObserver(forName: .init("io.github.abc3-mac.aipanel.snapshot"), object: nil, queue: .main) { [weak self] _ in Task { @MainActor in self?.snapshot() } }
        let host = DragHost(rootView: Panel(m: model))
        host.frame = NSRect(origin: .zero, size: host.fittingSize)
        let scr = NSScreen.main?.visibleFrame ?? NSRect(x: 0, y: 0, width: 1400, height: 900)
        win = NSWindow(contentRect: NSRect(x: scr.maxX - 280, y: scr.minY + 24, width: 250, height: 220), styleMask: [.borderless], backing: .buffered, defer: false)
        win.isOpaque = false; win.backgroundColor = .clear; win.hasShadow = true
        applyLevel()
        NotificationCenter.default.addObserver(forName: UserDefaults.didChangeNotification, object: nil, queue: .main) { [weak self] _ in Task { @MainActor in self?.applyLevel() } }
        win.collectionBehavior = [.canJoinAllSpaces, .stationary, .ignoresCycle]
        win.isMovableByWindowBackground = true
        win.contentView = host
        // First run (no remembered place): lower right of the main screen, clear of the Dock.
        if !win.setFrameUsingName("AIPanel3") { win.setFrame(NSRect(x: scr.maxX - 324, y: scr.minY + 24, width: 300, height: 405), display: true) }
        win.setFrameAutosaveName("AIPanel3")
        win.orderFrontRegardless()
        model.start()
        Timer.scheduledTimer(withTimeInterval: 2, repeats: true) { [weak self] _ in Task { @MainActor in
            self?.applyLevel()
            guard let w = self?.win, let v = w.contentView else { return }
            let s = v.fittingSize
            if abs(s.height - w.frame.height) > 1 { var f = w.frame; f.origin.y += f.height - s.height; f.size = s; w.setFrame(f, display: true) } }
        }
    }
}
MainActor.assumeIsolated {
    let app = NSApplication.shared
    let delegate = AppDelegate()
    app.delegate = delegate
    app.setActivationPolicy(.accessory)
    app.run()
}
