package com.jarvis.assistant

import android.os.Build
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyInfo
import android.security.keystore.KeyProperties
import android.util.Base64
import java.io.IOException
import java.security.KeyFactory
import java.security.KeyPairGenerator
import java.security.KeyStore
import java.security.Signature
import java.security.spec.ECGenParameterSpec
import java.security.cert.Certificate

/**
 * Hardware-backed P-256 signing identity for the future Owner Mobile protocol.
 *
 * This class deliberately does not register an owner or authorize an API call.
 * The backend challenge/registration protocol must be implemented before these
 * signatures can be used for privileged actions.
 */
data class OwnerAttestedKeyMaterial(
    val publicKeyBase64: String,
    val certificateChainBase64: List<String>,
    val hardwareBacked: Boolean,
    val attestationChallengeBase64: String,
)

class AndroidOwnerSigningKey(
    private val alias: String = DEFAULT_ALIAS
) {
    @Synchronized
    @Throws(IOException::class)
    fun publicKeyBase64(): String {
        val pair = getOrCreateHardwareBackedKeyPair()
        return Base64.encodeToString(pair.public.encoded, Base64.NO_WRAP)
    }

    @Synchronized
    @Throws(IOException::class)
    fun signChallenge(challenge: String): String {
        require(challenge.isNotBlank() && challenge.length <= MAX_CHALLENGE_LENGTH) {
            "Owner challenge is empty or too large."
        }
        val pair = getOrCreateHardwareBackedKeyPair()
        return try {
            val signer = Signature.getInstance("SHA256withECDSA")
            signer.initSign(pair.private)
            signer.update(challenge.toByteArray(Charsets.UTF_8))
            Base64.encodeToString(signer.sign(), Base64.NO_WRAP)
        } catch (error: Exception) {
            throw IOException("Could not sign the Owner Mobile challenge.", error)
        }
    }

    @Synchronized
    @Throws(IOException::class)
    fun isHardwareBacked(): Boolean {
        val pair = getOrCreateHardwareBackedKeyPair()
        return hardwareBacked(pair.private)
    }


    /**
     * Generate a new key whose Android Key Attestation extension is bound to
     * the server-issued, one-time bootstrap challenge. This never reuses an
     * existing key because an older key may not carry the required challenge.
     * The server must validate the full certificate chain and attestation
     * extension against Google's current trusted roots before enrollment.
     */
    @Synchronized
    @Throws(IOException::class)
    fun createAttestedKeyMaterial(attestationChallenge: ByteArray): OwnerAttestedKeyMaterial {
        require(attestationChallenge.size in 16..128) {
            "Attestation challenge must contain 16-128 random bytes."
        }
        val store = KeyStore.getInstance(ANDROID_KEYSTORE).apply { load(null) }
        if (store.containsAlias(alias)) {
            throw IOException("An Owner signing key already exists; do not replace it during enrollment.")
        }

        val generated = try {
            generateAttestedPreferredKeyPair(attestationChallenge)
        } catch (error: Exception) {
            deleteKey()
            throw IOException("Could not create an attested Owner Mobile key.", error)
        }

        try {
            validateP256(generated)
            if (!hardwareBacked(generated.private)) {
                deleteKey()
                throw IOException("Owner Mobile requires a hardware-backed attested key.")
            }
            val refreshedStore = KeyStore.getInstance(ANDROID_KEYSTORE).apply { load(null) }
            val chain: Array<Certificate> = refreshedStore.getCertificateChain(alias)
                ?: throw IOException("Android Keystore did not return an attestation certificate chain.")
            if (chain.size < 2) {
                throw IOException("Attestation certificate chain is incomplete.")
            }
            if (!chain.first().publicKey.encoded.contentEquals(generated.public.encoded)) {
                throw IOException("Attestation leaf certificate does not match the generated Owner key.")
            }
            val encodedChain = chain.map { certificate ->
                Base64.encodeToString(certificate.encoded, Base64.NO_WRAP)
            }
            return OwnerAttestedKeyMaterial(
                publicKeyBase64 = Base64.encodeToString(generated.public.encoded, Base64.NO_WRAP),
                certificateChainBase64 = encodedChain,
                hardwareBacked = true,
                attestationChallengeBase64 = Base64.encodeToString(attestationChallenge, Base64.NO_WRAP),
            )
        } catch (error: Exception) {
            deleteKey()
            if (error is IOException) throw error
            throw IOException("Could not validate attested Owner Mobile key material.", error)
        }
    }

    private fun generateAttestedPreferredKeyPair(challenge: ByteArray): java.security.KeyPair {
        if (Build.VERSION.SDK_INT < 24) {
            throw IOException("Android Key Attestation requires Android 7.0 or newer.")
        }
        if (Build.VERSION.SDK_INT >= 28) {
            try {
                return generateAttestedKeyPair(challenge, strongBox = true)
            } catch (_: Exception) {
                // StrongBox is optional. Retry with TEE using the same challenge.
                deleteKey()
            }
        }
        return generateAttestedKeyPair(challenge, strongBox = false)
    }

    private fun generateAttestedKeyPair(
        challenge: ByteArray,
        strongBox: Boolean,
    ): java.security.KeyPair {
        val generator = KeyPairGenerator.getInstance(
            KeyProperties.KEY_ALGORITHM_EC,
            ANDROID_KEYSTORE
        )
        val builder = KeyGenParameterSpec.Builder(
            alias,
            KeyProperties.PURPOSE_SIGN or KeyProperties.PURPOSE_VERIFY
        )
            .setAlgorithmParameterSpec(ECGenParameterSpec("secp256r1"))
            .setDigests(KeyProperties.DIGEST_SHA256)
            .setUserAuthenticationRequired(false)
            .setAttestationChallenge(challenge)

        if (strongBox && Build.VERSION.SDK_INT >= 28) {
            builder.setIsStrongBoxBacked(true)
        }
        generator.initialize(builder.build())
        return generator.generateKeyPair()
    }

    @Synchronized
    fun deleteKey() {
        try {
            val store = KeyStore.getInstance(ANDROID_KEYSTORE).apply { load(null) }
            store.deleteEntry(alias)
        } catch (error: Exception) {
            throw IllegalStateException("Could not delete the Owner Mobile signing key.", error)
        }
    }

    private fun getOrCreateHardwareBackedKeyPair(): java.security.KeyPair {
        try {
            val store = KeyStore.getInstance(ANDROID_KEYSTORE).apply { load(null) }
            val existingPrivate = store.getKey(alias, null) as? java.security.PrivateKey
            val existingCertificate = store.getCertificate(alias)
            if (existingPrivate != null && existingCertificate != null) {
                val pair = java.security.KeyPair(existingCertificate.publicKey, existingPrivate)
                validateP256(pair)
                if (!hardwareBacked(existingPrivate)) {
                    throw IOException("Owner Mobile requires a hardware-backed Android Keystore.")
                }
                return pair
            }

            // Never replace a partial/corrupt identity silently.
            if (existingPrivate != null || existingCertificate != null) {
                throw IOException("Owner Mobile signing key is incomplete; secure recovery is required.")
            }

            val generated = generatePreferredKeyPair(preferStrongBox = Build.VERSION.SDK_INT >= 28)
            validateP256(generated)
            if (!hardwareBacked(generated.private)) {
                deleteKey()
                throw IOException("This device has no verified hardware-backed Keystore for Owner Mobile.")
            }
            return generated
        } catch (error: IOException) {
            throw error
        } catch (error: Exception) {
            throw IOException("Could not access the Android Owner Mobile Keystore.", error)
        }
    }

    private fun generatePreferredKeyPair(preferStrongBox: Boolean): java.security.KeyPair {
        if (preferStrongBox) {
            try {
                return generateKeyPairWithStrongBox(strongBox = true)
            } catch (_: Exception) {
                // StrongBox is optional. Remove a possibly partial alias before
                // retrying with TEE; this path is reached only after the caller
                // confirmed that no pre-existing Owner key/certificate exists.
                deleteKey()
            }
        }
        return generateKeyPairWithStrongBox(strongBox = false)
    }

    private fun generateKeyPairWithStrongBox(strongBox: Boolean): java.security.KeyPair {
        val generator = KeyPairGenerator.getInstance(
            KeyProperties.KEY_ALGORITHM_EC,
            ANDROID_KEYSTORE
        )
        val builder = KeyGenParameterSpec.Builder(
            alias,
            KeyProperties.PURPOSE_SIGN or KeyProperties.PURPOSE_VERIFY
        )
            .setAlgorithmParameterSpec(ECGenParameterSpec("secp256r1"))
            .setDigests(KeyProperties.DIGEST_SHA256)
            .setUserAuthenticationRequired(false)

        if (strongBox && Build.VERSION.SDK_INT >= 28) {
            builder.setIsStrongBoxBacked(true)
        }
        generator.initialize(builder.build())
        return generator.generateKeyPair()
    }

    private fun validateP256(pair: java.security.KeyPair) {
        val ecKey = pair.public as? java.security.interfaces.ECPublicKey
            ?: throw IOException("Owner Mobile public key is not an EC key.")
        if (ecKey.params.curve.field.fieldSize != 256 ||
            ecKey.params.order.bitLength() != 256
        ) {
            throw IOException("Owner Mobile key must use the P-256 curve.")
        }
    }

    private fun hardwareBacked(privateKey: java.security.PrivateKey): Boolean {
        return try {
            val factory = KeyFactory.getInstance(privateKey.algorithm, ANDROID_KEYSTORE)
            val info = factory.getKeySpec(privateKey, KeyInfo::class.java)
            info.isInsideSecureHardware
        } catch (error: Exception) {
            throw IOException("Could not verify Owner Mobile hardware-backed key storage.", error)
        }
    }

    companion object {
        const val DEFAULT_ALIAS = "jarvis_owner_signing_p256_v1"
        private const val ANDROID_KEYSTORE = "AndroidKeyStore"
        private const val MAX_CHALLENGE_LENGTH = 4096
    }
}
