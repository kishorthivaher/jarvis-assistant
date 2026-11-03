package com.jarvis.assistant

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

private val JarvisCyan = Color(0xFF42D9F5)
private val JarvisMuted = Color(0xFF8FA8BD)

/**
 * Native pairing-code access screen matching the J.A.R.V.I.S. Figma direction.
 * The caller owns pairing state and must submit the code to JarvisAndroidDeviceAgent;
 * this composable never authenticates locally or stores credentials.
 */
@Composable
internal fun JarvisPairingAccessScreen(
    pairingCode: String,
    onPairingCodeChange: (String) -> Unit,
    onUnlock: () -> Unit,
    onForgotCode: () -> Unit,
    isLoading: Boolean,
    statusMessage: String?
) {
    Box(
        modifier = Modifier
            .fillMaxSize()
            .background(
                Brush.verticalGradient(
                    listOf(Color(0xFF050B16), Color(0xFF09182A), Color(0xFF030812))
                )
            )
            .padding(horizontal = 26.dp),
        contentAlignment = Alignment.Center
    ) {
        Column(
            modifier = Modifier.fillMaxWidth(),
            horizontalAlignment = Alignment.CenterHorizontally
        ) {
            Box(
                modifier = Modifier
                    .size(112.dp)
                    .border(1.dp, JarvisCyan.copy(alpha = 0.55f), CircleShape)
                    .padding(10.dp)
                    .border(1.dp, JarvisCyan.copy(alpha = 0.28f), CircleShape),
                contentAlignment = Alignment.Center
            ) {
                Box(
                    modifier = Modifier
                        .size(68.dp)
                        .clip(CircleShape)
                        .background(
                            Brush.radialGradient(
                                listOf(JarvisCyan.copy(alpha = 0.28f), Color.Transparent)
                            )
                        ),
                    contentAlignment = Alignment.Center
                ) {
                    Text(
                        "J",
                        color = Color.White,
                        fontSize = 48.sp,
                        fontWeight = FontWeight.Light
                    )
                }
            }

            Spacer(Modifier.height(24.dp))
            Text(
                "J.A.R.V.I.S.",
                color = Color.White,
                fontSize = 27.sp,
                fontWeight = FontWeight.SemiBold,
                letterSpacing = 5.sp
            )
            Spacer(Modifier.height(7.dp))
            Text(
                "PERSONAL AI INTERFACE",
                color = JarvisCyan,
                fontSize = 10.sp,
                letterSpacing = 3.sp
            )
            Spacer(Modifier.height(6.dp))
            Text(
                "JUST A RATHER VERY INTELLIGENT SYSTEM",
                color = JarvisMuted,
                fontSize = 8.sp,
                letterSpacing = 1.25.sp,
                textAlign = TextAlign.Center
            )

            Spacer(Modifier.height(42.dp))
            Text(
                "ENCRYPTED SECURE ACCESS",
                color = JarvisCyan,
                fontSize = 10.sp,
                letterSpacing = 2.4.sp
            )
            Spacer(Modifier.height(18.dp))
            Text(
                "Enter your pairing code",
                color = Color.White,
                fontSize = 19.sp,
                fontWeight = FontWeight.Medium
            )
            Spacer(Modifier.height(8.dp))
            Text(
                "Enter the 8-digit one-time code generated by your JARVIS owner device.",
                color = JarvisMuted,
                fontSize = 12.sp,
                lineHeight = 18.sp,
                textAlign = TextAlign.Center
            )
            Spacer(Modifier.height(22.dp))

            BasicTextField(
                value = pairingCode,
                onValueChange = { onPairingCodeChange(it.filter(Char::isDigit).take(8)) },
                keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.NumberPassword),
                visualTransformation = PasswordVisualTransformation(),
                singleLine = true,
                textStyle = TextStyle(color = Color.Transparent, fontSize = 1.sp),
                modifier = Modifier.fillMaxWidth().height(54.dp),
                decorationBox = { innerTextField ->
                    Box {
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.spacedBy(7.dp)
                        ) {
                            repeat(8) { index ->
                                val hasDigit = index < pairingCode.length
                                val active = index == pairingCode.length && pairingCode.length < 8
                                Box(
                                    modifier = Modifier
                                        .weight(1f)
                                        .height(54.dp)
                                        .clip(RoundedCornerShape(10.dp))
                                        .background(Color(0xFF102238))
                                        .border(
                                            BorderStroke(
                                                if (active) 1.5.dp else 1.dp,
                                                if (active) JarvisCyan else Color(0xFF29445D)
                                            ),
                                            RoundedCornerShape(10.dp)
                                        ),
                                    contentAlignment = Alignment.Center
                                ) {
                                    Text(
                                        if (hasDigit) "•" else "—",
                                        color = if (hasDigit) JarvisCyan else JarvisMuted.copy(alpha = 0.55f),
                                        fontSize = 22.sp,
                                        fontWeight = FontWeight.Bold
                                    )
                                }
                            }
                        }
                        innerTextField()
                    }
                }
            )

            if (!statusMessage.isNullOrBlank()) {
                Spacer(Modifier.height(12.dp))
                Text(
                    statusMessage,
                    color = Color(0xFFFFB86B),
                    fontSize = 12.sp,
                    textAlign = TextAlign.Center
                )
            }

            Spacer(Modifier.height(24.dp))
            Button(
                onClick = onUnlock,
                enabled = pairingCode.length == 8 && !isLoading,
                modifier = Modifier
                    .fillMaxWidth()
                    .height(54.dp),
                shape = RoundedCornerShape(12.dp),
                colors = ButtonDefaults.buttonColors(
                    containerColor = JarvisCyan,
                    contentColor = Color(0xFF04101D),
                    disabledContainerColor = Color(0xFF244254),
                    disabledContentColor = JarvisMuted
                )
            ) {
                Text(
                    if (isLoading) "CONNECTING SECURELY…" else "UNLOCK JARVIS",
                    fontSize = 13.sp,
                    fontWeight = FontWeight.Bold,
                    letterSpacing = 2.sp
                )
            }

            Spacer(Modifier.height(14.dp))
            Text(
                "Need a new code?",
                color = JarvisCyan,
                fontSize = 12.sp,
                modifier = Modifier.clickable(onClick = onForgotCode)
                    .padding(8.dp)
            )

            Spacer(Modifier.height(48.dp))
            Box(
                modifier = Modifier
                    .width(54.dp)
                    .height(1.dp)
                    .background(JarvisCyan.copy(alpha = 0.45f))
            )
            Spacer(Modifier.height(14.dp))
            Text(
                "PRIVATE BY DESIGN. SECURE BY DEFAULT.",
                color = JarvisMuted,
                fontSize = 9.sp,
                letterSpacing = 1.5.sp,
                textAlign = TextAlign.Center
            )
        }
    }
}
