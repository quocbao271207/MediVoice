import AVFoundation
import SwiftUI

private struct Phrase: Decodable, Identifiable {
    enum Language: String, Decodable { case vi, en }
    let sourceLanguage: Language
    let source: String
    let translation: String
    let requiresConfirmation: Bool

    var id: String { sourceLanguage.rawValue + ":" + source }
    var outputVoice: String { sourceLanguage == .vi ? "en-US" : "vi-VN" }

    static func bundled() -> [Phrase]? {
        guard let url = Bundle.main.url(forResource: "Phrases", withExtension: "json"),
              let data = try? Data(contentsOf: url), data.count <= 256_000,
              let phrases = try? JSONDecoder().decode([Phrase].self, from: data),
              !phrases.isEmpty, Set(phrases.map(\.id)).count == phrases.count,
              phrases.allSatisfy({ !$0.source.isEmpty && !$0.translation.isEmpty })
        else { return nil }
        return phrases
    }
}

@main
struct MediVoiceApp: App {
    private let phrases = Phrase.bundled()

    var body: some Scene {
        WindowGroup {
            NavigationStack {
                if let phrases {
                    PhraseBook(phrases: phrases)
                } else {
                    ContentUnavailableView("Không thể đọc bộ câu", systemImage: "exclamationmark.triangle",
                                           description: Text("Hãy kiểm tra lại bản cài đặt."))
                }
            }
            .safeAreaInset(edge: .bottom) {
                Text("Bản thử nghiệm, không thay thế phiên dịch viên hay đánh giá lâm sàng.")
                    .font(.footnote)
                    .multilineTextAlignment(.center)
                    .padding(10)
                    .frame(maxWidth: .infinity)
                    .background(.bar)
            }
            .tint(Color(red: 0.02, green: 0.37, blue: 0.39))
            .preferredColorScheme(.light)
        }
    }
}

private struct PhraseBook: View {
    let phrases: [Phrase]
    @State private var language: Phrase.Language = .vi

    var body: some View {
        List {
            Picker("Chiều dịch", selection: $language) {
                Text("Việt → Anh").tag(Phrase.Language.vi)
                Text("Anh → Việt").tag(Phrase.Language.en)
            }
            .pickerStyle(.segmented)
            Section("Sổ câu ngoại tuyến") {
                ForEach(phrases.filter { $0.sourceLanguage == language }) { phrase in
                    NavigationLink {
                        PhraseCard(phrase: phrase)
                    } label: {
                        Text(phrase.source).font(.title3).padding(.vertical, 6)
                    }
                }
            }
        }
        .navigationTitle("MediVoice Edge")
    }
}

private struct PhraseCard: View {
    let phrase: Phrase
    @Environment(\.scenePhase) private var phase
    @State private var speaker = AVSpeechSynthesizer()
    @State private var asking = false

    private var voice: AVSpeechSynthesisVoice? {
        AVSpeechSynthesisVoice.speechVoices().first { $0.language == phrase.outputVoice }
    }

    private func speak(confirmed: Bool) {
        guard phase == .active, !phrase.requiresConfirmation || confirmed, let voice else { return }
        speaker.stopSpeaking(at: .immediate)
        let utterance = AVSpeechUtterance(string: phrase.translation)
        utterance.voice = voice
        speaker.speak(utterance)
    }

    private func reset() {
        asking = false
        speaker.stopSpeaking(at: .immediate)
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 24) {
                Text(phrase.source).font(.title2)
                Divider()
                Text(phrase.translation).font(.largeTitle.bold())
                if voice != nil {
                    Button {
                        if phrase.requiresConfirmation {
                            asking = true
                        } else {
                            speak(confirmed: false)
                        }
                    } label: {
                        Label("Đọc bản dịch", systemImage: "speaker.wave.2.fill")
                            .frame(maxWidth: .infinity)
                    }
                    .buttonStyle(.borderedProminent)
                    .alert("Đã đối chiếu cả hai câu?", isPresented: $asking) {
                        Button("Hủy", role: .cancel) {}
                        Button("Đã đối chiếu, phát") { speak(confirmed: true) }
                    } message: {
                        Text(phrase.source + "\n\n" + phrase.translation)
                    }
                    Button("Dừng đọc", role: .cancel) { reset() }
                        .buttonStyle(.bordered)
                } else {
                    Label("Thiếu giọng đọc phù hợp trên máy. Chỉ hiện chữ.", systemImage: "speaker.slash")
                }
            }
            .padding()
            .controlSize(.large)
        }
        .navigationTitle("Câu song ngữ")
        .navigationBarTitleDisplayMode(.inline)
        .onDisappear { reset() }
        .onChange(of: phase) { _, newPhase in
            if newPhase != .active { reset() }
        }
    }
}
