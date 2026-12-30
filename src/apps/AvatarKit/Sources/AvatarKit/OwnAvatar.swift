import CoreGraphics
import Foundation
import ImageIO
import SwiftUI
import UniformTypeIdentifiers

/// An avatar of a member's own, as the AI wrote its recipe (docs/contract.md, "Avatars"). The app checks and draws
/// it, with the same rules as the ready-made ones. A drawing that passes is a look like any other
/// (`AvatarLook.read(recipeJSON:)`). One that does not goes back to the AI with what is wrong and a picture of it.
public enum OwnAvatar {
    /// How many times a pixel is enlarged in the picture for the AI, so that one can be told from its neighbour.
    static let enlarged = 8

    /// What is wrong with a recipe, for the AI to mend: each rule it breaks and where, all at once. Empty when the
    /// app draws it as it is. A recipe that cannot be read at all has one fault, which names what cannot be read.
    /// These sentences go to the AI, not to the member.
    public static func faults(recipeJSON: String) -> [String] {
        do {
            let (recipe, eyes) = try AvatarRecipe.parsed(Data(recipeJSON.utf8))
            return recipe.brokenRules(eyes: eyes).map(\.says)
        } catch RecipeError.notJSON {
            return ["The recipe is not a JSON object."] // not shown: for the AI
        } catch RecipeError.wrongVersion {
            return ["\"version\" must be \(AvatarRecipe.version)."] // not shown: for the AI
        } catch RecipeError.badField(let field) {
            return ["\"\(field.prefix(120))\" is missing or is not in the form the recipe format asks for."] // not shown: for the AI
        } catch {
            return ["The recipe cannot be read."] // not shown: for the AI
        }
    }

    /// The drawing as a PNG on a light background, for the AI to look at; also of a drawing that breaks a rule, since
    /// that is the one to mend. Nil when the recipe cannot be read, so that there is nothing to draw.
    public static func picture(recipeJSON: String) -> Data? {
        guard let (recipe, _) = try? AvatarRecipe.parsed(Data(recipeJSON.utf8)) else { return nil }
        let small = AvatarArtist(look: .asWritten(recipe)).image(AvatarPose(), in: .light)
        let side = PixelCanvas.size * enlarged
        guard let context = CGContext(data: nil, width: side, height: side, bitsPerComponent: 8, bytesPerRow: 0,
                                      space: CGColorSpace(name: CGColorSpace.sRGB)!,
                                      bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue) else { return nil }
        // The light background of the app, so that the AI sees the drawing as a member would.
        context.setFillColor(CGColor(srgbRed: 0.98, green: 0.96, blue: 0.97, alpha: 1))
        context.fill(CGRect(x: 0, y: 0, width: side, height: side))
        context.interpolationQuality = .none
        context.draw(small, in: CGRect(x: 0, y: 0, width: side, height: side))
        guard let large = context.makeImage() else { return nil }
        let data = NSMutableData()
        guard let destination = CGImageDestinationCreateWithData(data, UTType.png.identifier as CFString, 1, nil)
        else { return nil }
        CGImageDestinationAddImage(destination, large, nil)
        return CGImageDestinationFinalize(destination) ? data as Data : nil
    }
}
