// olhar_video_mac.swift
//
// O olho do olhar_video.py num Mac que não tem ffmpeg. Usa só o que já vem no macOS
// (AVFoundation, CoreGraphics, ImageIO, Foundation): nada para baixar nem instalar.
// Quem chama é o olhar_video.py; à mão, é assim:
//
//   swift olhar_video_mac.swift ficha <vídeo>
//   swift olhar_video_mac.swift olhar <vídeo> --pasta <pasta> --tempos 0.10,1.00,2.00
//         [--ritmo 2.0] [--largura-quadro 540] [--largura-folha 270] [--colunas 4]
//
// "ficha" responde duração, largura, altura (já com o giro), quadros por segundo, codec
// e se tem áudio. "olhar" grava q-01.jpg, q-02.jpg... e folha.jpg na pasta e responde as
// medidas dos alertas: trechos pretos, trechos de imagem parada, silêncios, volume médio
// e a caixa da parte acesa de cada quadro medido. A resposta é um JSON na saída.
//
// Códigos de saída: 0 deu certo; 2 não é um vídeo que o macOS abra; outro número é erro
// (a resposta traz "erro" e "detalhe").
//
// Escrito para compilador e macOS antigos (Swift 5, macOS 12): usa de propósito as
// chamadas antigas da AVFoundation, que esperam a resposta na hora. O compilador novo
// avisa que elas são antigas ("deprecated"); é só aviso.

import AVFoundation
import CoreGraphics
import Foundation
import ImageIO

// Os mesmos limites do caminho do ffmpeg (função medir do olhar_video.py).
// Se mudar um aqui, mude lá também, e o contrário.
enum Limite {
    static let pretoPixel = 0.10        // blackdetect pix_th=0.10: até 10% da luz ainda é preto
    static let pretoParte = 0.98        // parte do quadro que tem de estar preta (padrão do blackdetect)
    static let pretoMinimoS = 0.4       // blackdetect d=0.4
    static let paradoRuido = 0.003      // freezedetect n=0.003
    static let paradoMinimoS = 1.5      // freezedetect d=1.5
    static let silencioDb = -45.0       // silencedetect n=-45dB
    static let silencioMinimoS = 1.5    // silencedetect d=1.5
    static let recorteLimite = 24       // cropdetect limit=24
    static let volumeMinimoDb = -91.0   // o que o volumedetect responde para silêncio total
    static let fila = 8                 // quadros guardados para pôr em ordem de tempo
    static let qualidadeJPEG = 0.7
}

// ── resposta ────────────────────────────────────────────────────────────────

func arred(_ valor: Double) -> Any {
    if !valor.isFinite { return NSNull() }
    return (valor * 1_000_000.0).rounded() / 1_000_000.0
}

func responder(_ objeto: [String: Any]) {
    var dados = Data("{\"erro\": \"resposta_torta\"}".utf8)
    if JSONSerialization.isValidJSONObject(objeto),
       let feito = try? JSONSerialization.data(withJSONObject: objeto, options: []) {
        dados = feito
    }
    FileHandle.standardOutput.write(dados)
    FileHandle.standardOutput.write(Data("\n".utf8))
}

func desistir(_ codigo: Int32, _ erro: String, _ detalhe: String) -> Never {
    responder(["erro": erro, "detalhe": detalhe])
    exit(codigo)
}

// ── abrir o vídeo ───────────────────────────────────────────────────────────

struct Video {
    let asset: AVURLAsset
    let faixa: AVAssetTrack
    let largura: Int               // como o decodificador entrega, antes do giro
    let altura: Int
    let giro: CGAffineTransform
    let deLado: Bool               // girado 90 ou 270 graus: largura e altura trocam
    let faixaCheia: Bool           // luz de 0 a 255 (senão de 16 a 235, o comum)
    let codec: String?

    var larguraExibida: Int { return deLado ? altura : largura }
    var alturaExibida: Int { return deLado ? largura : altura }
}

/// O nome do codec como o ffprobe escreve, para a ficha sair igual nos dois caminhos.
func nomeDoCodec(_ codigo: FourCharCode) -> String? {
    let letras = [UInt8((codigo >> 24) & 0xFF), UInt8((codigo >> 16) & 0xFF),
                  UInt8((codigo >> 8) & 0xFF), UInt8(codigo & 0xFF)]
    let texto = (String(bytes: letras, encoding: .ascii) ?? "").trimmingCharacters(in: .whitespaces)
    switch texto {
    case "avc1", "avc3": return "h264"
    case "hvc1", "hev1": return "hevc"
    case "mp4v": return "mpeg4"
    case "jpeg", "mjpa", "mjpb": return "mjpeg"
    case "av01": return "av1"
    case "vp09": return "vp9"
    case "apch", "apcn", "apcs", "apco", "ap4h", "ap4x": return "prores"
    case "": return nil
    default: return texto
    }
}

func abrir(_ caminho: String) -> Video {
    let asset = AVURLAsset(url: URL(fileURLWithPath: caminho), options: nil)
    guard let faixa = asset.tracks(withMediaType: AVMediaType.video).first else {
        desistir(2, "nao_e_video", "o macOS não achou imagem de vídeo neste arquivo")
    }
    var largura = 0
    var altura = 0
    var codec: String? = nil
    var cheia = false
    if let primeira = faixa.formatDescriptions.first {
        let descricao = primeira as! CMFormatDescription
        let medidas = CMVideoFormatDescriptionGetDimensions(descricao)
        largura = Int(medidas.width)
        altura = Int(medidas.height)
        codec = nomeDoCodec(CMFormatDescriptionGetMediaSubType(descricao))
        if let marca = CMFormatDescriptionGetExtension(descricao, extensionKey: kCMFormatDescriptionExtension_FullRangeVideo) {
            cheia = (marca as? NSNumber)?.boolValue ?? false
        }
    }
    if largura <= 0 || altura <= 0 {
        let natural = faixa.naturalSize
        largura = Int(abs(natural.width).rounded())
        altura = Int(abs(natural.height).rounded())
    }
    let giro = faixa.preferredTransform
    let deLado = abs(giro.b) > 0.5 && abs(giro.c) > 0.5 && abs(giro.a) < 0.5 && abs(giro.d) < 0.5
    return Video(asset: asset, faixa: faixa, largura: largura, altura: altura, giro: giro,
                 deLado: deLado, faixaCheia: cheia, codec: codec)
}

func fichaDe(_ video: Video) -> [String: Any] {
    var duracao = CMTimeGetSeconds(video.asset.duration)
    if !duracao.isFinite || duracao < 0 { duracao = 0 }
    let ritmo = Double(video.faixa.nominalFrameRate)
    var ficha: [String: Any] = [
        "duracao_s": arred(duracao),
        "largura": video.larguraExibida,
        "altura": video.alturaExibida,
        "quadros_por_segundo": NSNull(),
        "codec": NSNull(),
        "tem_audio": !video.asset.tracks(withMediaType: AVMediaType.audio).isEmpty,
    ]
    if ritmo.isFinite && ritmo > 0 { ficha["quadros_por_segundo"] = arred(ritmo) }
    if let nome = video.codec { ficha["codec"] = nome }
    return ficha
}

// ── quadros e folha ─────────────────────────────────────────────────────────

/// A conta do "scale=L:-2" do ffmpeg: altura na proporção, arredondada para número par.
func alturaPar(_ larguraAlvo: Int, _ largura: Int, _ altura: Int) -> Int {
    if largura <= 0 || altura <= 0 { return larguraAlvo }
    let metade = (Double(larguraAlvo) * Double(altura) / (Double(largura) * 2.0)).rounded()
    return max(2, Int(metade) * 2)
}

func novaTela(_ largura: Int, _ altura: Int) -> CGContext? {
    guard largura > 0, altura > 0, let cores = CGColorSpace(name: CGColorSpace.sRGB) else { return nil }
    let tela = CGContext(data: nil, width: largura, height: altura, bitsPerComponent: 8, bytesPerRow: 0,
                         space: cores, bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue)
    tela?.interpolationQuality = .high
    return tela
}

func desenhar(_ imagem: CGImage, largura: Int, altura: Int) -> CGImage? {
    guard let tela = novaTela(largura, altura) else { return nil }
    tela.draw(imagem, in: CGRect(x: 0, y: 0, width: largura, height: altura))
    return tela.makeImage()
}

func gravarJPEG(_ imagem: CGImage, em caminho: String) -> Bool {
    let destino = URL(fileURLWithPath: caminho) as CFURL
    guard let arquivo = CGImageDestinationCreateWithURL(destino, "public.jpeg" as CFString, 1, nil) else { return false }
    let ajustes = [kCGImageDestinationLossyCompressionQuality as String: Limite.qualidadeJPEG] as CFDictionary
    CGImageDestinationAddImage(arquivo, imagem, ajustes)
    return CGImageDestinationFinalize(arquivo)
}

/// Grava q-01.jpg, q-02.jpg... (o número é a posição do tempo na lista) e devolve os que deram certo.
func tirarQuadros(_ video: Video, pasta: String, tempos: [Double], larguraQuadro: Int) -> [(numero: Int, imagem: CGImage)] {
    let gerador = AVAssetImageGenerator(asset: video.asset)
    gerador.appliesPreferredTrackTransform = true
    gerador.requestedTimeToleranceBefore = CMTime.zero  // o quadro do instante pedido, não o mais fácil
    gerador.requestedTimeToleranceAfter = CMTime.zero
    let alturaQuadro = alturaPar(larguraQuadro, video.larguraExibida, video.alturaExibida)
    var feitos: [(numero: Int, imagem: CGImage)] = []
    var numero = 0
    for tempo in tempos {
        numero += 1
        autoreleasepool {
            let quando = CMTime(seconds: tempo, preferredTimescale: 600)
            guard let cru = try? gerador.copyCGImage(at: quando, actualTime: nil),
                  let pronto = desenhar(cru, largura: larguraQuadro, altura: alturaQuadro) else { return }
            let nome = String(format: "q-%02d.jpg", numero)
            if gravarJPEG(pronto, em: (pasta as NSString).appendingPathComponent(nome)) {
                feitos.append((numero: numero, imagem: pronto))
            }
        }
    }
    return feitos
}

/// A folha: todos os quadros lado a lado, na ordem, fundo preto onde sobrar lugar.
func montarFolha(_ quadros: [CGImage], em caminho: String, larguraCelula: Int, colunas: Int) -> Bool {
    guard quadros.count >= 2, colunas > 0, let primeiro = quadros.first else { return false }
    let alturaCelula = alturaPar(larguraCelula, primeiro.width, primeiro.height)
    let linhas = (quadros.count + colunas - 1) / colunas
    let largura = larguraCelula * colunas
    let altura = alturaCelula * linhas
    guard let tela = novaTela(largura, altura) else { return false }
    tela.setFillColor(red: 0, green: 0, blue: 0, alpha: 1)
    tela.fill(CGRect(x: 0, y: 0, width: largura, height: altura))
    var posicao = 0
    for quadro in quadros {
        let coluna = posicao % colunas
        let linha = posicao / colunas
        // o zero do CoreGraphics fica embaixo: a primeira linha da folha é a de cima
        tela.draw(quadro, in: CGRect(x: coluna * larguraCelula, y: (linhas - 1 - linha) * alturaCelula,
                                     width: larguraCelula, height: alturaCelula))
        posicao += 1
    }
    guard let imagem = tela.makeImage() else { return false }
    return gravarJPEG(imagem, em: caminho)
}

// ── medidas da imagem: preto, parado e área útil ────────────────────────────

/// Cópia de um quadro como o decodificador entrega: a luz (um valor por ponto) e, se
/// houver, a cor (dois valores por ponto de cor), já sem as sobras de fim de linha.
final class Quadro {
    let pts: Double
    let largura: Int
    let altura: Int
    let valoresDeCor: Int
    let luz: UnsafeMutablePointer<UInt8>
    let cor: UnsafeMutablePointer<UInt8>?

    init?(_ imagem: CVPixelBuffer, pts: Double) {
        guard CVPixelBufferGetPlaneCount(imagem) >= 1,
              let baseLuz = CVPixelBufferGetBaseAddressOfPlane(imagem, 0) else { return nil }
        let w = CVPixelBufferGetWidthOfPlane(imagem, 0)
        let h = CVPixelBufferGetHeightOfPlane(imagem, 0)
        let passo = CVPixelBufferGetBytesPerRowOfPlane(imagem, 0)
        guard w > 0, h > 0, passo >= w else { return nil }
        self.pts = pts
        largura = w
        altura = h
        luz = Quadro.copiar(baseLuz, passo: passo, porLinha: w, linhas: h)
        var copiaDaCor: UnsafeMutablePointer<UInt8>? = nil
        var valores = 0
        if CVPixelBufferGetPlaneCount(imagem) >= 2, let baseCor = CVPixelBufferGetBaseAddressOfPlane(imagem, 1) {
            let porLinha = CVPixelBufferGetWidthOfPlane(imagem, 1) * 2
            let linhas = CVPixelBufferGetHeightOfPlane(imagem, 1)
            let passoCor = CVPixelBufferGetBytesPerRowOfPlane(imagem, 1)
            if porLinha > 0 && linhas > 0 && passoCor >= porLinha {
                copiaDaCor = Quadro.copiar(baseCor, passo: passoCor, porLinha: porLinha, linhas: linhas)
                valores = porLinha * linhas
            }
        }
        cor = copiaDaCor
        valoresDeCor = valores
    }

    deinit {
        luz.deallocate()
        cor?.deallocate()
    }

    private static func copiar(_ origem: UnsafeMutableRawPointer, passo: Int, porLinha: Int, linhas: Int) -> UnsafeMutablePointer<UInt8> {
        let destino = UnsafeMutablePointer<UInt8>.allocate(capacity: porLinha * linhas)
        if passo == porLinha {
            memcpy(destino, origem, porLinha * linhas)
        } else {
            var j = 0
            while j < linhas {
                memcpy(destino + j * porLinha, origem + j * passo, porLinha)
                j += 1
            }
        }
        return destino
    }
}

/// O quadro é preto quando 98% dos pontos, ou mais, têm luz até o limiar (a conta do blackdetect).
/// Para cedo quando já há pontos claros demais: quadro comum sai nas primeiras linhas.
func quadroPreto(_ quadro: Quadro, limiar: UInt8) -> Bool {
    let total = quadro.largura * quadro.altura
    let clarosDemais = Int((1.0 - Limite.pretoParte) * Double(total)) + 1
    let luz = quadro.luz
    var claros = 0
    var k = 0
    while k < total {
        let fimDoBloco = min(total, k + 4096)
        while k < fimDoBloco {
            if luz[k] > limiar { claros += 1 }
            k += 1
        }
        if claros > clarosDemais { return false }
    }
    return Double(total - claros) / Double(total) >= Limite.pretoParte
}

/// Soma das diferenças entre dois planos, a partir de `soma`. Para cedo ao passar de `teto`.
func somaDasDiferencas(_ a: UnsafeMutablePointer<UInt8>, _ b: UnsafeMutablePointer<UInt8>, _ total: Int, soma inicial: Int, teto: Int) -> Int {
    var soma = inicial
    var k = 0
    while k < total {
        let fimDoBloco = min(total, k + 4096)
        while k < fimDoBloco {
            let d = Int(a[k]) - Int(b[k])
            soma += d < 0 ? -d : d
            k += 1
        }
        if soma > teto { return soma }
    }
    return soma
}

/// Dois quadros são "o mesmo" quando a diferença média de todos os valores (luz e cor), de 0 a 1,
/// não passa do ruído: a conta do freezedetect. Para cedo quando já mudou com certeza.
func mesmaImagem(_ a: Quadro, _ b: Quadro) -> Bool {
    if a.largura != b.largura || a.altura != b.altura || a.valoresDeCor != b.valoresDeCor { return false }
    let valoresDeLuz = a.largura * a.altura
    let conta = valoresDeLuz + a.valoresDeCor
    let teto = Int(Limite.paradoRuido * 256.0 * Double(conta)) + 1
    var soma = somaDasDiferencas(a.luz, b.luz, valoresDeLuz, soma: 0, teto: teto)
    if soma > teto { return false }
    if let corA = a.cor, let corB = b.cor {
        soma = somaDasDiferencas(corA, corB, a.valoresDeCor, soma: soma, teto: teto)
        if soma > teto { return false }
    }
    return Double(soma) / Double(conta) / 256.0 <= Limite.paradoRuido
}

/// A caixa da parte acesa do quadro, como o cropdetect: x1, x2, y1, y2 (pontos da ponta,
/// contando). Linha ou coluna conta como acesa quando a luz média dela passa do limite.
/// Quadro todo apagado devolve a caixa virada (x1 > x2), que o olhar_video.py descarta.
func caixaAcesa(_ quadro: Quadro) -> [Int] {
    let largura = quadro.largura
    let altura = quadro.altura
    var somaDaLinha = [Int](repeating: 0, count: altura)
    var somaDaColuna = [Int](repeating: 0, count: largura)
    let luz = quadro.luz
    somaDaLinha.withUnsafeMutableBufferPointer { pl in
        somaDaColuna.withUnsafeMutableBufferPointer { pc in
            guard let linhas = pl.baseAddress, let colunas = pc.baseAddress else { return }
            var k = 0
            var j = 0
            while j < altura {
                var soma = 0
                var i = 0
                while i < largura {
                    let valor = Int(luz[k])
                    soma += valor
                    colunas[i] += valor
                    i += 1
                    k += 1
                }
                linhas[j] = soma
                j += 1
            }
        }
    }
    var y1 = -1
    var y2 = -1
    var x1 = -1
    var x2 = -1
    var j = 0
    while j < altura {
        if somaDaLinha[j] / largura > Limite.recorteLimite {
            if y1 < 0 { y1 = j }
            y2 = j
        }
        j += 1
    }
    var i = 0
    while i < largura {
        if somaDaColuna[i] / altura > Limite.recorteLimite {
            if x1 < 0 { x1 = i }
            x2 = i
        }
        i += 1
    }
    if x1 < 0 || y1 < 0 { return [largura - 1, 0, altura - 1, 0] }
    return [x1, x2, y1, y2]
}

/// Leva a caixa, medida no quadro como o decodificador entrega, para o vídeo como aparece (com o giro).
func girarCaixa(_ caixa: [Int], giro: CGAffineTransform, largura: Int, altura: Int) -> [Int] {
    let tudo = CGRect(x: 0, y: 0, width: largura, height: altura).applying(giro)
    if caixa[0] > caixa[1] || caixa[2] > caixa[3] {
        return [Int(tudo.width.rounded()) - 1, 0, Int(tudo.height.rounded()) - 1, 0]
    }
    let parte = CGRect(x: caixa[0], y: caixa[2], width: caixa[1] - caixa[0] + 1, height: caixa[3] - caixa[2] + 1)
        .applying(giro).offsetBy(dx: -tudo.minX, dy: -tudo.minY)
    return [Int(parte.minX.rounded()), Int(parte.maxX.rounded()) - 1,
            Int(parte.minY.rounded()), Int(parte.maxY.rounded()) - 1]
}

/// Recebe os quadros em ordem de tempo e marca os trechos pretos, os de imagem parada e a
/// caixa acesa, com as mesmas regras do blackdetect, do freezedetect e do cropdetect.
final class Medidor {
    var lidos = 0
    var pretos: [[Any]] = []
    var parados: [[Any]] = []
    var caixas: [[Int]] = []

    private let limiarPreto: UInt8
    private let ritmo: Double
    private let giro: CGAffineTransform
    private var pretoAberto = false
    private var pretoComeco = 0.0
    private var ultimoPts = 0.0
    private var referencia: Quadro? = nil   // o último quadro que mudou
    private var congelado = false
    private var paradoComeco = 0.0
    private var vagasMedidas = Set<Int>()   // uma medida de área a cada 1/ritmo segundo, como o "fps=" do ffmpeg

    init(limiarPreto: UInt8, ritmo: Double, giro: CGAffineTransform) {
        self.limiarPreto = limiarPreto
        self.ritmo = ritmo
        self.giro = giro
    }

    func recebe(_ quadro: Quadro) {
        lidos += 1

        if quadroPreto(quadro, limiar: limiarPreto) {
            if !pretoAberto {
                pretoAberto = true
                pretoComeco = quadro.pts
            }
        } else if pretoAberto {
            pretoAberto = false
            fechaPreto(quadro.pts)
        }
        ultimoPts = quadro.pts

        var igual = false
        if let anterior = referencia {
            let tempo = quadro.pts - anterior.pts
            igual = mesmaImagem(anterior, quadro)
            if tempo >= Limite.paradoMinimoS {
                if !congelado { paradoComeco = anterior.pts }
                if !igual { parados.append([arred(paradoComeco), arred(tempo)]) }
                congelado = igual
            }
        }
        if !igual { referencia = quadro }

        // O cropdetect pula as duas primeiras medidas; aqui também.
        let vaga = Int((quadro.pts * ritmo).rounded(.down))
        if vaga >= 2 && !vagasMedidas.contains(vaga) {
            vagasMedidas.insert(vaga)
            caixas.append(girarCaixa(caixaAcesa(quadro), giro: giro, largura: quadro.largura, altura: quadro.altura))
        }
    }

    func acabou() {
        if pretoAberto { fechaPreto(ultimoPts) }
        // parado até o fim: sem duração, o olhar_video.py conta até o fim do vídeo
        if congelado { parados.append([arred(paradoComeco), NSNull()]) }
        referencia = nil
    }

    private func fechaPreto(_ fim: Double) {
        if fim - pretoComeco >= Limite.pretoMinimoS {
            pretos.append([arred(pretoComeco), arred(fim - pretoComeco)])
        }
    }
}

/// Lê o vídeo inteiro uma vez, quadro a quadro, do jeito que está gravado (luz e cor, sem
/// passar por RGB), para medir os mesmos números que o ffmpeg mede.
func medirImagem(_ video: Video, ritmo: Double) -> (medidor: Medidor, problema: String?) {
    let formato = video.faixaCheia ? kCVPixelFormatType_420YpCbCr8BiPlanarFullRange
                                   : kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange
    let teto = video.faixaCheia ? Limite.pretoPixel * 255.0 : 16.0 + Limite.pretoPixel * 219.0
    let medidor = Medidor(limiarPreto: UInt8(max(0.0, min(255.0, teto))), ritmo: ritmo, giro: video.giro)
    let leitor: AVAssetReader
    do {
        leitor = try AVAssetReader(asset: video.asset)
    } catch {
        return (medidor, "não abri o leitor de quadros: \(error.localizedDescription)")
    }
    let ajustes: [String: Any] = [kCVPixelBufferPixelFormatTypeKey as String: NSNumber(value: formato)]
    let saida = AVAssetReaderTrackOutput(track: video.faixa, outputSettings: ajustes)
    saida.alwaysCopiesSampleData = false
    guard leitor.canAdd(saida) else { return (medidor, "o leitor não aceitou a trilha de vídeo") }
    leitor.add(saida)
    guard leitor.startReading() else {
        return (medidor, "o leitor não começou: \(leitor.error?.localizedDescription ?? "sem motivo")")
    }

    var fila: [Quadro] = []   // se os quadros chegarem fora de ordem, espera alguns e põe em ordem de tempo
    var continua = true
    while continua {
        autoreleasepool {
            guard let pedaco = saida.copyNextSampleBuffer() else {
                continua = false
                return
            }
            guard let imagem = CMSampleBufferGetImageBuffer(pedaco) else { return }
            let pts = CMTimeGetSeconds(CMSampleBufferGetPresentationTimeStamp(pedaco))
            guard pts.isFinite, pts >= 0 else { return }
            CVPixelBufferLockBaseAddress(imagem, CVPixelBufferLockFlags.readOnly)
            let copia = Quadro(imagem, pts: pts)
            CVPixelBufferUnlockBaseAddress(imagem, CVPixelBufferLockFlags.readOnly)
            guard let novo = copia else { return }
            var lugar = fila.count
            while lugar > 0 && fila[lugar - 1].pts > novo.pts { lugar -= 1 }
            fila.insert(novo, at: lugar)
            if fila.count > Limite.fila { medidor.recebe(fila.removeFirst()) }
        }
    }
    for quadro in fila { medidor.recebe(quadro) }
    fila.removeAll()
    medidor.acabou()
    if leitor.status == AVAssetReader.Status.failed {
        return (medidor, "a leitura dos quadros parou no meio: \(leitor.error?.localizedDescription ?? "sem motivo")")
    }
    return (medidor, nil)
}

// ── medidas do som: silêncio e volume ───────────────────────────────────────

/// Lê o som inteiro em PCM. Silêncio: todos os canais abaixo de -45 dB por 1,5 s ou mais
/// (como o silencedetect). Volume: a média do som todo, em dB (como o mean_volume).
func medirSom(_ asset: AVAsset) -> (silencios: [[Any]], volume: Any) {
    guard let faixa = asset.tracks(withMediaType: AVMediaType.audio).first,
          let leitor = try? AVAssetReader(asset: asset) else { return ([], NSNull()) }
    let ajustes: [String: Any] = [
        AVFormatIDKey: NSNumber(value: kAudioFormatLinearPCM),
        AVLinearPCMBitDepthKey: NSNumber(value: 32),
        AVLinearPCMIsFloatKey: NSNumber(value: true),
        AVLinearPCMIsBigEndianKey: NSNumber(value: false),
        AVLinearPCMIsNonInterleaved: NSNumber(value: false),
    ]
    let saida = AVAssetReaderTrackOutput(track: faixa, outputSettings: ajustes)
    saida.alwaysCopiesSampleData = false
    guard leitor.canAdd(saida) else { return ([], NSNull()) }
    leitor.add(saida)
    guard leitor.startReading() else { return ([], NSNull()) }

    let limite = Float(pow(10.0, Limite.silencioDb / 20.0))
    var silencios: [[Any]] = []
    var somaDosQuadrados = 0.0
    var contados = 0
    var calados = 0        // instantes calados em seguida
    var comeco = 0.0       // onde a sequência calada começou
    var fim = 0.0          // fim do último pedaço lido
    var precisos = Int.max // instantes calados em seguida que fazem um silêncio
    var reserva = [Float](repeating: 0, count: 0)
    var continua = true
    while continua {
        autoreleasepool {
            guard let pedaco = saida.copyNextSampleBuffer() else {
                continua = false
                return
            }
            guard let bloco = CMSampleBufferGetDataBuffer(pedaco),
                  let descricao = CMSampleBufferGetFormatDescription(pedaco),
                  let formato = CMAudioFormatDescriptionGetStreamBasicDescription(descricao) else { return }
            let canais = Int(formato.pointee.mChannelsPerFrame)
            let taxa = formato.pointee.mSampleRate
            guard canais > 0, taxa > 0 else { return }
            let instantes = CMBlockBufferGetDataLength(bloco) / (4 * canais)
            guard instantes > 0 else { return }
            let valores = instantes * canais
            if reserva.count < valores { reserva = [Float](repeating: 0, count: valores) }
            let copia = reserva.withUnsafeMutableBytes { destino -> OSStatus in
                guard let lugar = destino.baseAddress else { return -1 }
                return CMBlockBufferCopyDataBytes(bloco, atOffset: 0, dataLength: valores * 4, destination: lugar)
            }
            guard copia == kCMBlockBufferNoErr else { return }
            var inicio = CMTimeGetSeconds(CMSampleBufferGetPresentationTimeStamp(pedaco))
            if !inicio.isFinite { inicio = fim }
            precisos = max(1, Int((Limite.silencioMinimoS * taxa).rounded()))
            reserva.withUnsafeBufferPointer { origem in
                guard let som = origem.baseAddress else { return }
                var q = 0
                var k = 0
                while q < instantes {
                    var calado = true
                    var c = 0
                    while c < canais {
                        let valor = som[k]
                        somaDosQuadrados += Double(valor) * Double(valor)
                        if !(valor < limite && valor > -limite) { calado = false }
                        k += 1
                        c += 1
                    }
                    if calado {
                        if calados == 0 { comeco = inicio + Double(q) / taxa }
                        calados += 1
                    } else {
                        if calados >= precisos {
                            silencios.append([arred(comeco), arred(inicio + Double(q) / taxa - comeco)])
                        }
                        calados = 0
                    }
                    q += 1
                }
            }
            contados += valores
            fim = inicio + Double(instantes) / taxa
        }
    }
    if calados >= precisos { silencios.append([arred(comeco), arred(fim - comeco)]) }
    if contados == 0 { return (silencios, NSNull()) }
    let media = somaDosQuadrados / Double(contados)
    if !media.isFinite { return (silencios, NSNull()) }
    let volume = media > 0 ? max(Limite.volumeMinimoDb, 10.0 * log10(media)) : Limite.volumeMinimoDb
    return (silencios, (volume * 10.0).rounded() / 10.0)
}

// ── comando ─────────────────────────────────────────────────────────────────

func principal() -> Int32 {
    let pedido = CommandLine.arguments
    let uso = "uso: olhar_video_mac ficha <vídeo> | olhar <vídeo> --pasta <pasta> --tempos 0.10,1.00"
    guard pedido.count >= 3 else { desistir(64, "uso", uso) }
    let comando = pedido[1]
    let caminho = pedido[2]
    var opcoes: [String: String] = [:]
    var i = 3
    while i + 1 < pedido.count {
        opcoes[pedido[i]] = pedido[i + 1]
        i += 2
    }
    guard FileManager.default.isReadableFile(atPath: caminho) else {
        desistir(1, "nao_achei", "não achei o vídeo, ou não posso ler: \(caminho)")
    }
    let video = abrir(caminho)
    if comando == "ficha" {
        responder(["ficha": fichaDe(video)])
        return 0
    }
    guard comando == "olhar", let pasta = opcoes["--pasta"] else { desistir(64, "uso", uso) }
    var ePasta: ObjCBool = false
    guard FileManager.default.fileExists(atPath: pasta, isDirectory: &ePasta), ePasta.boolValue else {
        desistir(1, "sem_pasta", "a pasta dos quadros não existe: \(pasta)")
    }
    let tempos = (opcoes["--tempos"] ?? "").split(separator: ",").compactMap { Double(String($0)) }
    let larguraQuadro = max(2, Int(opcoes["--largura-quadro"] ?? "") ?? 540)
    let larguraFolha = max(2, Int(opcoes["--largura-folha"] ?? "") ?? 270)
    let colunas = max(1, Int(opcoes["--colunas"] ?? "") ?? 4)
    var ritmo = Double(opcoes["--ritmo"] ?? "") ?? 1.0
    if !ritmo.isFinite || ritmo <= 0 { ritmo = 1.0 }

    let quadros = tirarQuadros(video, pasta: pasta, tempos: tempos, larguraQuadro: larguraQuadro)
    let folha = montarFolha(quadros.map { $0.imagem }, em: (pasta as NSString).appendingPathComponent("folha.jpg"),
                            larguraCelula: larguraFolha, colunas: colunas)
    let imagem = medirImagem(video, ritmo: ritmo)
    if imagem.medidor.lidos == 0 {
        // Sem ler nenhum quadro não há medida: melhor parar do que responder "sem alerta".
        desistir(4, "nao_li_quadros", imagem.problema ?? "o macOS não entregou nenhum quadro deste vídeo")
    }
    let som = medirSom(video.asset)
    responder([
        "ficha": fichaDe(video),
        "quadros": quadros.map { $0.numero },
        "folha": folha,
        "medidas": [
            "preto": imagem.medidor.pretos,
            "parado": imagem.medidor.parados,
            "silencio": som.silencios,
            "volume_medio_db": som.volume,
            "caixas": imagem.medidor.caixas,
            "quadros_lidos": imagem.medidor.lidos,
            "problema": imagem.problema.map { $0 as Any } ?? NSNull(),
        ] as [String: Any],
    ])
    return 0
}

exit(principal())
