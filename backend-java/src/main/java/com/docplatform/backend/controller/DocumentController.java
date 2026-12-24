package com.docplatform.backend.controller;

import com.docplatform.backend.entity.Document;
import com.docplatform.backend.service.DocumentService;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.multipart.MultipartFile;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.client.SimpleClientHttpRequestFactory;
import org.springframework.web.client.HttpStatusCodeException;
import org.springframework.web.client.RestTemplate;
import org.springframework.http.HttpEntity;
import org.springframework.http.HttpHeaders;
import org.springframework.http.MediaType;
import java.time.Duration;
import java.util.Map;
import java.util.HashMap;

import java.io.IOException;

@RestController
@RequestMapping("/api")
@CrossOrigin(origins = "http://localhost:3000")
public class DocumentController {

    private static final Logger log = LoggerFactory.getLogger(DocumentController.class);

    @Autowired
    private DocumentService documentService;

    @Value("${chat.service.url}")
    private String chatServiceUrl;

    @PostMapping("/upload")
    public ResponseEntity<?> uploadDocument(@RequestParam("file") MultipartFile file) {
        try {
            if (file.isEmpty()) {
                return ResponseEntity.badRequest().body("File is empty");
            }

            Document savedDoc = documentService.uploadFile(file);
            return ResponseEntity.ok(savedDoc);

        } catch (IOException e) {
            log.error("Failed to store uploaded file", e);
            return ResponseEntity.internalServerError().body("Error uploading file: " + e.getMessage());
        }
    }

    @GetMapping("/documents/{id}")
    public ResponseEntity<Document> getDocument(@PathVariable Long id) {
        return documentService.getDocument(id)
                .map(ResponseEntity::ok)
                .orElse(ResponseEntity.notFound().build());
    }

    // Queues a FAILED document again. 409 if it isn't FAILED (e.g. already retrying).
    @PostMapping("/documents/{id}/retry")
    public ResponseEntity<?> retryDocument(@PathVariable Long id) {
        return switch (documentService.retryDocument(id)) {
            case QUEUED -> ResponseEntity.ok(documentService.getDocument(id).orElseThrow());
            case NOT_FAILED -> ResponseEntity.status(409)
                    .body(Map.of("error", "Only failed documents can be retried"));
            case NOT_FOUND -> ResponseEntity.notFound().build();
        };
    }

    @PostMapping("/chat")
    public ResponseEntity<?> chatWithDocument(@RequestBody Map<String, String> payload) {
        String question = payload.get("question");

        // LLM answers are slow, but a stuck call must not hold a request thread forever
        SimpleClientHttpRequestFactory requestFactory = new SimpleClientHttpRequestFactory();
        requestFactory.setConnectTimeout(Duration.ofSeconds(5));
        requestFactory.setReadTimeout(Duration.ofSeconds(120));
        RestTemplate restTemplate = new RestTemplate(requestFactory);

        HttpHeaders headers = new HttpHeaders();
        headers.setContentType(MediaType.APPLICATION_JSON);

        Map<String, String> requestBody = new HashMap<>();
        requestBody.put("question", question);

        HttpEntity<Map<String, String>> requestEntity = new HttpEntity<>(requestBody, headers);

        try {
            ResponseEntity<Map> response = restTemplate.postForEntity(chatServiceUrl, requestEntity, Map.class);
            return ResponseEntity.ok(response.getBody());
        } catch (HttpStatusCodeException e) {
            log.warn("Chat service returned {}", e.getStatusCode());
            // Pass the chat service's own status and JSON error through unchanged
            return ResponseEntity.status(e.getStatusCode())
                    .contentType(MediaType.APPLICATION_JSON)
                    .body(e.getResponseBodyAsString());
        } catch (Exception e) {
            log.error("Could not reach chat service", e);
            return ResponseEntity.status(502).body(Map.of("error", "Error talking to AI Service: " + e.getMessage()));
        }
    }
}