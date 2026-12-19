// Transcreve a fala de um vídeo no próprio Mac, com o que já vem no macOS 26 (Speech).
// Quem chama é o ouvir_video.py, ao lado deste. Não baixa nada, não manda o vídeo para lugar
// nenhum e não pede permissão: só usa o idioma que já está instalado no Mac.
//
//   swift ouvir_video_mac.swift idiomas
//   swift ouvir_video_mac.swift ouvir <vídeo ou áudio> <idioma, ex.: pt-BR>
//
// A resposta é sempre um JSON. Com "erro", o código de saída é diferente de zero.

import AVFoundation
import Foundation
import Speech

func responde(_ corpo: [String: Any], _ codigo: Int32 = 0) -> Never {
    let dados = (try? JSONSerialization.data(withJSONObject: corpo, options: [.sortedKeys])) ?? Data("{\"erro\":\"json\"}".utf8)
    FileHandle.standardOutput.write(dados)
    exit(codigo)
}

func redondo(_ n: Double, _ casas: Double = 100) -> Double {
    n.isFinite ? (n * casas).rounded() / casas : 0
}

let pedido = Array(CommandLine.arguments.dropFirst())
let instalados = await SpeechTranscriber.installedLocales.map { $0.identifier(.bcp47) }.sorted()

if pedido.first == "idiomas" {
    responde(["disponivel": SpeechTranscriber.isAvailable, "instalados": instalados])
}
guard pedido.count == 3, pedido[0] == "ouvir" else {
    responde(["erro": "uso", "detalhe": "ouvir <arquivo> <idioma>"], 2)
}

let endereco = URL(fileURLWithPath: pedido[1])
let idioma = Locale(identifier: pedido[2])

guard SpeechTranscriber.isAvailable else {
    responde(["erro": "sem_transcritor"], 3)
}
guard instalados.contains(idioma.identifier(.bcp47)) else {
    responde(["erro": "idioma_nao_instalado", "idioma": pedido[2], "instalados": instalados], 3)
}

// Arquivo que não é mídia não tem faixa nenhuma; vídeo mudo tem imagem e não tem som.
let midia = AVURLAsset(url: endereco)
let faixas = (try? await midia.load(.tracks)) ?? []
if faixas.isEmpty {
    responde(["erro": "nao_e_video"], 2)
}
if !faixas.contains(where: { $0.mediaType == .audio }) {
    responde(["tem_audio": false, "trechos": [[String: Any]]()])
}

do {
    let som = try AVAudioFile(forReading: endereco)
    let transcritor = SpeechTranscriber(
        locale: idioma,
        transcriptionOptions: [],
        reportingOptions: [],
        attributeOptions: [.audioTimeRange, .transcriptionConfidence]
    )
    let analisador = SpeechAnalyzer(modules: [transcritor])
    let leitura = Task { () -> [[String: Any]] in
        var trechos: [[String: Any]] = []
        for try await achado in transcritor.results {
            let texto = String(achado.text.characters).trimmingCharacters(in: .whitespacesAndNewlines)
            if texto.isEmpty { continue }
            var certezas: [Double] = []
            var duvidas: [String] = []
            // O trecho inteiro começa antes da primeira palavra (leva junto a pausa): o começo
            // e o fim de verdade são os da primeira e da última palavra.
            var de = Double.infinity
            var ate = 0.0
            for palavra in achado.text.runs {
                let escrita = String(achado.text[palavra.range].characters).trimmingCharacters(in: .whitespacesAndNewlines)
                if escrita.isEmpty { continue }
                if let quando = palavra.audioTimeRange {
                    de = min(de, quando.start.seconds)
                    ate = max(ate, quando.end.seconds)
                }
                if let certeza = palavra.transcriptionConfidence {
                    certezas.append(certeza)
                    if certeza < 0.5 { duvidas.append(escrita) }
                }
            }
            trechos.append([
                "comeca_s": redondo(de.isFinite ? de : achado.range.start.seconds),
                "termina_s": redondo(ate > 0 ? ate : achado.range.end.seconds),
                "texto": texto,
                "certeza": redondo(certezas.isEmpty ? 0 : certezas.reduce(0, +) / Double(certezas.count)),
                "palavras_em_duvida": duvidas,
            ])
        }
        return trechos
    }
    if let fim = try await analisador.analyzeSequence(from: som) {
        try await analisador.finalizeAndFinish(through: fim)
    } else {
        await analisador.cancelAndFinishNow()
    }
    responde(["tem_audio": true, "trechos": try await leitura.value])
} catch {
    responde(["erro": "nao_ouvi", "detalhe": String(describing: error)], 4)
}
