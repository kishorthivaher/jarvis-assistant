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
import java.security.spec.X509EncodedKeySpec

/**
 * Hardware-backed P-256 signing identity for the future Owner Mobile protocol.
 *
 * This class deliberately does not register an owner or authorize an API call.
 * The backend challenge/registration protocol must be implemented before these
 * signatures can be used for privileged actions.
 */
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
