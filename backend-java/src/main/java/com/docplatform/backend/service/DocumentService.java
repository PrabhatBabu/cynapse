package com.docplatform.backend.service;

import com.docplatform.backend.entity.Document;
import com.docplatform.backend.repository.DocumentRepository;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.amqp.rabbit.core.RabbitTemplate;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.stereotype.Service;
import org.springframework.web.multipart.MultipartFile;

import java.io.File;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.util.Optional;

@Service
public class DocumentService {

    private static final Logger log = LoggerFactory.getLogger(DocumentService.class);

    @Autowired
    private DocumentRepository documentRepository;

    @Autowired
    private RabbitTemplate rabbitTemplate;

    private final String UPLOAD_DIR = "uploads/";

    public Optional<Document> getDocument(Long id) {
        return documentRepository.findById(id);
    }

    public Document uploadFile(MultipartFile file) throws IOException {
        // Create upload directory
        File directory = new File(UPLOAD_DIR);
        if (!directory.exists()) {
            directory.mkdirs();
        }

        // Save to disk
        String originalFilename = file.getOriginalFilename();
        String filePath = UPLOAD_DIR + originalFilename;
        Path path = Paths.get(filePath);
        Files.write(path, file.getBytes());
        String absolutePath = path.toAbsolutePath().toString();
        log.info("Saved uploaded file to {}", absolutePath);

        // Save metadata to Database
        Document doc = new Document();
        doc.setFilename(originalFilename);
        doc.setContentType(file.getContentType());
        doc.setSize(file.getSize());

        // Save the text status & filename, not full path yet
        doc.setFilePath(originalFilename);
        doc.setStatus("PENDING");

        Document savedDoc = documentRepository.save(doc);

        // Send message to RabbitMQ
        rabbitTemplate.convertAndSend("doc_queue", String.valueOf(savedDoc.getId()));

        return savedDoc;
    }
}